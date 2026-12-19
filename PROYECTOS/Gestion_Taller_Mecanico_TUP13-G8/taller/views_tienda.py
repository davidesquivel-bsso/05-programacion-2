"""Tienda pública (sin login) y gestión de los pedidos en el panel."""
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import notificaciones
from .forms import CheckoutForm
from .models import Pedido, Repuesto
from .tienda import MAX_POR_PRODUCTO, Carrito, crear_pedido
from .utils import limitar
from .views import _badge, _lista, _normalizar_pedido, gestion_requerida


def tienda_activa(vista):
    @wraps(vista)
    def envoltura(request, *args, **kwargs):
        if not settings.TIENDA_ACTIVA:
            raise Http404
        return vista(request, *args, **kwargs)
    return envoltura


def _entero(valor, defecto=1):
    try:
        return int(valor)
    except (TypeError, ValueError):
        return defecto


# ---------------------------------------------------------------- catálogo
@tienda_activa
def tienda(request):
    base = Repuesto.objects.filter(en_tienda=True)
    q = request.GET.get("q", "").strip()
    categoria = request.GET.get("categoria", "")
    productos = base
    if q:
        productos = productos.filter(Q(nombre__icontains=q) | Q(descripcion__icontains=q) | Q(codigo__icontains=q))
    if categoria in Repuesto.Categoria.values:
        productos = productos.filter(categoria=categoria)
    else:
        categoria = ""
    conteo = dict(base.values_list("categoria").annotate(n=Count("pk")))
    categorias = [(valor, etiqueta, conteo[valor]) for valor, etiqueta in Repuesto.Categoria.choices if valor in conteo]
    pagina = Paginator(productos.order_by("nombre"), 12).get_page(request.GET.get("pagina"))
    filtros = "".join(f"&{k}={v}" for k, v in (("q", q), ("categoria", categoria)) if v)
    return render(request, "tienda/lista.html", {"pagina": pagina, "q": q, "categoria": categoria,
                                                 "categorias": categorias, "filtros": filtros})


@tienda_activa
def producto(request, pk):
    producto = get_object_or_404(Repuesto, pk=pk, en_tienda=True)
    parecidos = Repuesto.objects.filter(en_tienda=True, categoria=producto.categoria).exclude(pk=pk)[:4]
    return render(request, "tienda/producto.html", {"p": producto, "parecidos": parecidos,
                                                    "maximo": min(max(producto.stock, 0), MAX_POR_PRODUCTO)})


# ---------------------------------------------------------------- carrito
@tienda_activa
@require_POST
def carrito_agregar(request, pk):
    producto = get_object_or_404(Repuesto, pk=pk, en_tienda=True)
    carrito = Carrito(request.session)
    cantidad = max(_entero(request.POST.get("cantidad")), 1)
    if producto.stock <= 0:
        messages.error(request, f"«{producto.nombre}» está sin stock por ahora.")
    else:
        ya = carrito.items.get(pk, 0)
        nueva = min(ya + cantidad, producto.stock)
        carrito.fijar(pk, nueva)
        if ya + cantidad > producto.stock:
            messages.warning(request, f"Solo quedan {producto.stock} unidades de «{producto.nombre}»; las dejamos en tu carrito.")
        else:
            messages.success(request, f"«{producto.nombre}» se agregó al carrito.")
    destino = request.POST.get("next", "")
    if destino and url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(destino)
    return redirect("carrito")


@tienda_activa
def carrito(request):
    carrito = Carrito(request.session)
    if request.method == "POST":
        for pk in list(carrito.items):
            if f"quitar_{pk}" in request.POST:
                carrito.fijar(pk, 0)
            else:
                carrito.fijar(pk, _entero(request.POST.get(f"cant_{pk}"), carrito.items[pk]))
        messages.success(request, "Carrito actualizado.")
        return redirect("carrito")
    lineas = carrito.lineas()
    vigentes = {l["producto"].pk for l in lineas}
    for pk in list(carrito.items):  # saca lo que ya no se vende
        if pk not in vigentes:
            carrito.fijar(pk, 0)
    return render(request, "tienda/carrito.html", {
        "lineas": lineas, "subtotal": carrito.subtotal(lineas), "hay_problemas": any(not l["alcanza"] for l in lineas)})


@tienda_activa
def checkout(request):
    carrito = Carrito(request.session)
    lineas = carrito.lineas()
    if not lineas:
        messages.info(request, "Tu carrito está vacío.")
        return redirect("tienda")
    if any(not l["alcanza"] for l in lineas):
        messages.error(request, "Hay productos sin stock suficiente. Ajustá las cantidades para continuar.")
        return redirect("carrito")
    form = CheckoutForm(request.POST or None, initial={"entrega": Pedido.Entrega.RETIRO, "metodo_pago": Pedido.Metodo.TALLER})
    if request.method == "POST":
        if not limitar(request, "pedido", maximo=5, ventana=600):
            messages.error(request, "Hiciste varios pedidos seguidos. Esperá unos minutos o llamanos por teléfono.")
        elif form.is_valid():
            datos = {k: v for k, v in form.cleaned_data.items() if k != "web"}
            try:
                pedido = crear_pedido(carrito, datos)
            except ValidationError as e:
                messages.error(request, " ".join(e.messages))
                return redirect("carrito")
            carrito.vaciar()
            notificaciones.notificar_pedido(pedido)
            return redirect("pedido_detalle", codigo=pedido.codigo)
    return render(request, "tienda/checkout.html", {
        "form": form, "lineas": lineas, "subtotal": carrito.subtotal(lineas), "costo_envio": settings.TIENDA_COSTO_ENVIO})


def pedido_detalle(request, codigo):
    """Seguimiento público del pedido: se entra con el código, sin cuenta."""
    if not limitar(request, "pedido_detalle", maximo=60):
        return render(request, "seguimiento_buscar.html", {"error": "Demasiadas consultas. Esperá un minuto."}, status=429)
    codigo = _normalizar_pedido(codigo)
    pedido = Pedido.objects.prefetch_related("items").filter(codigo=codigo).first() if codigo else None
    if not pedido:
        return render(request, "seguimiento_buscar.html", {"error": "No encontramos un pedido con ese código."}, status=404)
    return render(request, "tienda/pedido.html", {"pedido": pedido, "items": pedido.items.all(),
                                                  "datos_transferencia": settings.TIENDA_DATOS_TRANSFERENCIA})


# ---------------------------------------------------------------- panel
@gestion_requerida
def pedido_lista(request):
    qs = Pedido.objects.prefetch_related("items")
    q = request.GET.get("q", "").strip()
    estado = request.GET.get("estado", "")
    if q:
        qs = qs.filter(Q(codigo__icontains=q) | Q(nombre__icontains=q) | Q(telefono__icontains=q))
    if estado in Pedido.Estado.values:
        qs = qs.filter(estado=estado)
    filas = [{"url": reverse("pedido_panel", args=[p.pk]), "celdas": [
        p.codigo, p.nombre, p.get_entrega_display(), _badge(p.estado_texto, f"ped-{p.estado}"), {"dinero": p.total},
        f"{p.creado:%d/%m/%Y %H:%M}"]} for p in qs[:200]]
    extra = {"estados": Pedido.Estado.choices, "estado_actual": estado}
    return _lista(request, "Pedidos de la tienda", ["Código", "Cliente", "Entrega", "Estado", "Total", "Fecha"], filas, extra=extra)


@gestion_requerida
def pedido_panel(request, pk):
    pedido = get_object_or_404(Pedido.objects.prefetch_related("items"), pk=pk)
    return render(request, "pedido_panel.html", {"pedido": pedido, "items": pedido.items.all()})


@gestion_requerida
@require_POST
def pedido_accion(request, pk):
    pedido = get_object_or_404(Pedido, pk=pk)
    ya_pagado = bool(pedido.pagado_en)
    try:
        pedido.cambiar_estado(request.POST.get("estado", ""))
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
        return redirect("pedido_panel", pk=pk)
    notificaciones.notificar_pedido(pedido)
    if pedido.estado == Pedido.Estado.CANCELADO:
        aviso = "Pedido cancelado y stock devuelto."
        if ya_pagado:
            aviso += " Ya estaba pagado: acordate de devolverle el dinero al cliente."
        messages.success(request, aviso)
    else:
        messages.success(request, f"Pedido: {pedido.estado_texto.lower()}.")
    return redirect("pedido_panel", pk=pk)
