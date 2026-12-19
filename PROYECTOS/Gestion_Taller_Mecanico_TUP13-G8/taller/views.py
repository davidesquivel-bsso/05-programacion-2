import json
import hmac
import re
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import F, Q, Sum
from django.db.models.functions import TruncMonth
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import bot, notificaciones
from .forms import (CambioEstadoForm, ClienteForm, ItemForm, OrdenForm, PagoForm, PresupuestoForm, RepuestoForm,
                    ServicioForm, TurnoForm, VehiculoForm)
from .models import Cliente, ItemOrden, Orden, Pago, Pedido, Repuesto, Servicio, Solicitud, Turno, Vehiculo
from .utils import limitar, qr_svg
from .whatsapp import enviar_texto, firma_valida


# ---------------------------------------------------------------- permisos
def es_gestion(user):
    """Administración y recepción. Los mecánicos tienen una vista más acotada."""
    return bool(user and user.is_authenticated and (user.is_superuser or user.groups.filter(name="Recepcion").exists()))


def gestion_requerida(vista):
    @wraps(vista)
    @login_required
    def envoltura(request, *args, **kwargs):
        if not es_gestion(request.user):
            raise PermissionDenied
        return vista(request, *args, **kwargs)
    return envoltura


def ordenes_visibles(user):
    qs = Orden.objects.select_related("vehiculo__cliente", "mecanico").prefetch_related("items", "pagos")
    if not es_gestion(user):
        qs = qs.filter(Q(mecanico=user) | Q(mecanico__isnull=True))
    return qs


# ---------------------------------------------------------------- utilidades de vistas
def _guardar(request, form_class, instance, titulo, volver, inicial=None):
    form = form_class(request.POST or None, request.FILES or None, instance=instance, initial=inicial)
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        messages.success(request, "Cambios guardados." if instance else "Registro creado.")
        return redirect(obj.get_absolute_url())
    return render(request, "form.html", {"form": form, "titulo": titulo, "volver": volver})


def _lista(request, titulo, columnas, filas, nuevo=None, buscar=True, extra=None):
    ctx = {"titulo": titulo, "columnas": columnas, "filas": filas, "nuevo": nuevo, "buscar": buscar,
           "q": request.GET.get("q", ""), "extra": extra, "con_acciones": any(f.get("acciones") for f in filas)}
    return render(request, "lista.html", ctx)


def _badge(texto, clase):
    return {"texto": texto, "badge": clase}


def _errores(request, e):
    messages.error(request, " ".join(e.messages))


# ---------------------------------------------------------------- panel
@login_required
def dashboard(request):
    hoy = timezone.localdate()
    ordenes = ordenes_visibles(request.user)
    por_estado = [
        {"valor": v, "etiqueta": etiqueta, "cantidad": ordenes.filter(estado=v).count()}
        for v, etiqueta in Orden.Estado.choices
    ]
    ctx = {
        "por_estado": por_estado,
        "en_curso": sum(e["cantidad"] for e in por_estado if e["valor"] != Orden.Estado.FINALIZADO),
        "turnos_hoy": Turno.objects.filter(fecha_hora__date=hoy, estado__in=Turno.ACTIVOS).select_related("vehiculo__cliente"),
        "bajo_stock": Repuesto.objects.filter(stock__lte=F("stock_minimo"))[:8],
        "pend_presupuesto": ordenes.filter(presupuesto_estado=Orden.Presupuesto.PENDIENTE).count(),
        "recientes": ordenes.exclude(estado=Orden.Estado.FINALIZADO)[:6],
    }
    if es_gestion(request.user):
        pagos = Pago.objects.all()
        ctx["ingresos_mes"] = pagos.filter(fecha__year=hoy.year, fecha__month=hoy.month).aggregate(t=Sum("monto"))["t"] or 0
        ctx["saldo_pendiente"] = sum((o.saldo for o in Orden.objects.prefetch_related("items", "pagos") if o.saldo > 0), 0)
        meses = (pagos.annotate(mes=TruncMonth("fecha")).values("mes").annotate(total=Sum("monto")).order_by("-mes")[:6])
        meses = list(reversed(list(meses)))
        mayor = max([m["total"] for m in meses], default=0) or 1
        ctx["meses"] = [{"mes": m["mes"], "total": m["total"], "alto": int(m["total"] * 100 / mayor)} for m in meses]
        ctx["turnos_pendientes"] = Turno.objects.filter(estado=Turno.Estado.PENDIENTE, fecha_hora__gte=timezone.now()).count()
    return render(request, "dashboard.html", ctx)


# ---------------------------------------------------------------- clientes
@login_required
def cliente_lista(request):
    qs = Cliente.objects.prefetch_related("vehiculos")
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(nombre__icontains=q) | Q(apellido__icontains=q) | Q(telefono__icontains=q)
                       | Q(vehiculos__patente__icontains=q.replace(" ", ""))).distinct()
    filas = [{"url": c.get_absolute_url(), "celdas": [c.nombre_completo, c.telefono, ", ".join(v.patente for v in c.vehiculos.all()) or "-"]}
             for c in qs[:200]]
    return _lista(request, "Clientes", ["Cliente", "Teléfono", "Vehículos"], filas,
                  nuevo=("cliente_crear", "Nuevo cliente") if es_gestion(request.user) else None)


@login_required
def cliente_detalle(request, pk):
    cliente = get_object_or_404(Cliente, pk=pk)
    ordenes = Orden.objects.filter(vehiculo__cliente=cliente).select_related("vehiculo").prefetch_related("items", "pagos")
    if not es_gestion(request.user):
        ordenes = ordenes.filter(Q(mecanico=request.user) | Q(mecanico__isnull=True))
    return render(request, "cliente_detalle.html", {"cliente": cliente, "ordenes": ordenes,
                                                   "turnos": Turno.objects.filter(vehiculo__cliente=cliente)[:10]})


@gestion_requerida
def cliente_crear(request):
    return _guardar(request, ClienteForm, None, "Nuevo cliente", "cliente_lista")


@gestion_requerida
def cliente_editar(request, pk):
    return _guardar(request, ClienteForm, get_object_or_404(Cliente, pk=pk), "Editar cliente", "cliente_lista")


# ---------------------------------------------------------------- vehículos
@login_required
def vehiculo_lista(request):
    qs = Vehiculo.objects.select_related("cliente")
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(patente__icontains=q.replace(" ", "")) | Q(marca__icontains=q) | Q(modelo__icontains=q)
                       | Q(cliente__apellido__icontains=q))
    filas = [{"url": v.get_absolute_url(), "celdas": [v.patente, f"{v.marca} {v.modelo}", str(v.cliente), f"{v.kilometraje:,} km".replace(",", ".")]}
             for v in qs[:200]]
    return _lista(request, "Vehículos", ["Patente", "Vehículo", "Cliente", "Kilometraje"], filas,
                  nuevo=("vehiculo_crear", "Nuevo vehículo") if es_gestion(request.user) else None)


@login_required
def vehiculo_detalle(request, pk):
    vehiculo = get_object_or_404(Vehiculo.objects.select_related("cliente"), pk=pk)
    ordenes = vehiculo.ordenes.prefetch_related("items", "pagos")
    if not es_gestion(request.user):
        ordenes = ordenes.filter(Q(mecanico=request.user) | Q(mecanico__isnull=True))
    return render(request, "vehiculo_detalle.html", {"vehiculo": vehiculo, "ordenes": ordenes})


@gestion_requerida
def vehiculo_crear(request):
    inicial = {"cliente": request.GET.get("cliente")} if request.GET.get("cliente") else None
    return _guardar(request, VehiculoForm, None, "Nuevo vehículo", "vehiculo_lista", inicial)


@gestion_requerida
def vehiculo_editar(request, pk):
    return _guardar(request, VehiculoForm, get_object_or_404(Vehiculo, pk=pk), "Editar vehículo", "vehiculo_lista")


# ---------------------------------------------------------------- catálogo: servicios y repuestos
@login_required
def servicio_lista(request):
    qs = Servicio.objects.all()
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(nombre__icontains=q)
    gestion = es_gestion(request.user)
    filas = [{"url": reverse("servicio_editar", args=[s.pk]) if gestion else None,
              "celdas": [s.nombre, {"dinero": s.precio_base}, f"{s.horas_estimadas} h", "Activo" if s.activo else "Inactivo"]}
             for s in qs]
    return _lista(request, "Servicios", ["Servicio", "Precio base", "Duración estimada", "Estado"], filas,
                  nuevo=("servicio_crear", "Nuevo servicio") if gestion else None)


@gestion_requerida
def servicio_crear(request):
    return _guardar(request, ServicioForm, None, "Nuevo servicio", "servicio_lista")


@gestion_requerida
def servicio_editar(request, pk):
    return _guardar(request, ServicioForm, get_object_or_404(Servicio, pk=pk), "Editar servicio", "servicio_lista")


@login_required
def repuesto_lista(request):
    qs = Repuesto.objects.all()
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(nombre__icontains=q) | Q(codigo__icontains=q) | Q(proveedor__icontains=q))
    solo_bajo = request.GET.get("bajo") == "1"
    if solo_bajo:
        qs = qs.filter(stock__lte=F("stock_minimo"))
    gestion = es_gestion(request.user)
    filas = [{"url": reverse("repuesto_editar", args=[r.pk]) if gestion else None,
              "celdas": [r.codigo, r.nombre, _badge(f"{r.stock} en stock", "e-repuestos" if r.bajo_stock else "e-finalizado"),
                         {"dinero": r.precio_venta},
                         _badge("En la tienda", "e-finalizado") if r.en_tienda else "-"]} for r in qs[:300]]
    extra = {"enlace": ("repuesto_lista", "Ver todos" if solo_bajo else "Ver solo stock bajo", "" if solo_bajo else "?bajo=1")}
    return _lista(request, "Repuestos", ["Código", "Repuesto", "Stock", "Precio de venta", "Tienda"], filas,
                  nuevo=("repuesto_crear", "Nuevo repuesto") if gestion else None, extra=extra)


@gestion_requerida
def repuesto_crear(request):
    return _guardar(request, RepuestoForm, None, "Nuevo repuesto", "repuesto_lista")


@gestion_requerida
def repuesto_editar(request, pk):
    return _guardar(request, RepuestoForm, get_object_or_404(Repuesto, pk=pk), "Editar repuesto", "repuesto_lista")


# ---------------------------------------------------------------- órdenes
@login_required
def orden_lista(request):
    qs = ordenes_visibles(request.user)
    q = request.GET.get("q", "").strip()
    estado = request.GET.get("estado", "")
    if q:
        qs = qs.filter(Q(codigo__icontains=q) | Q(vehiculo__patente__icontains=q.replace(" ", ""))
                       | Q(vehiculo__cliente__apellido__icontains=q) | Q(vehiculo__cliente__nombre__icontains=q))
    if estado in Orden.Estado.values:
        qs = qs.filter(estado=estado)
    filas = []
    for o in qs[:200]:
        filas.append({"url": o.get_absolute_url(), "celdas": [
            o.codigo, f"{o.vehiculo.marca} {o.vehiculo.modelo} ({o.vehiculo.patente})", str(o.vehiculo.cliente),
            _badge(o.get_estado_display(), f"e-{o.estado}"),
            {"dinero": o.saldo} if o.total else "-",
        ]})
    extra = {"estados": Orden.Estado.choices, "estado_actual": estado}
    return _lista(request, "Órdenes de reparación", ["Código", "Vehículo", "Cliente", "Fase", "Saldo"], filas,
                  nuevo=("orden_crear", "Nueva orden") if es_gestion(request.user) else None, extra=extra)


@gestion_requerida
def orden_crear(request):
    inicial = {}
    if request.GET.get("vehiculo"):
        v = Vehiculo.objects.filter(pk=request.GET["vehiculo"]).first()
        if v:
            inicial = {"vehiculo": v.pk, "kilometraje_ingreso": v.kilometraje}
    form = OrdenForm(request.POST or None, initial=inicial)
    if request.method == "POST" and form.is_valid():
        orden = form.save()
        messages.success(request, f"Orden creada. Código de seguimiento: {orden.codigo}")
        return redirect(orden)
    return render(request, "form.html", {"form": form, "titulo": "Nueva orden de reparación", "volver": "orden_lista"})


@gestion_requerida
def orden_editar(request, pk):
    orden = get_object_or_404(Orden, pk=pk)
    return _guardar(request, OrdenForm, orden, f"Editar orden {orden.codigo}", "orden_lista")


def _contexto_orden(request, orden, **formularios):
    cambios = list(orden.cambios.select_related("usuario"))
    siguiente = orden.siguiente_estado
    ctx = {
        "orden": orden, "items": orden.items.select_related("servicio", "repuesto"), "cambios": reversed(cambios),
        "fases": orden.fases(cambios), "pagos": orden.pagos.select_related("usuario"),
        "item_form": ItemForm(), "pago_form": PagoForm(),
        "estado_form": CambioEstadoForm(initial={"estado": siguiente or orden.estado}),
        "presupuesto_form": PresupuestoForm(instance=orden),
        "siguiente": dict(Orden.Estado.choices).get(siguiente) if siguiente else None,
        "editable": orden.estado != Orden.Estado.FINALIZADO,
    }
    ctx.update(formularios)
    return ctx


@login_required
def orden_detalle(request, pk):
    orden = get_object_or_404(ordenes_visibles(request.user), pk=pk)
    return render(request, "orden_detalle.html", _contexto_orden(request, orden))


@login_required
@require_POST
def orden_item_agregar(request, pk):
    orden = get_object_or_404(ordenes_visibles(request.user), pk=pk)
    form = ItemForm(request.POST, instance=ItemOrden(orden=orden))
    if form.is_valid():
        try:
            reseteo = orden.agregar_item(form.save(commit=False))
        except ValidationError as e:
            _errores(request, e)
        else:
            messages.success(request, "Ítem agregado.")
            if reseteo:
                messages.warning(request, "El detalle cambió, así que el presupuesto hay que enviarlo de nuevo.")
        return redirect(orden)
    return render(request, "orden_detalle.html", _contexto_orden(request, orden, item_form=form))


@login_required
@require_POST
def orden_item_quitar(request, pk, item_pk):
    orden = get_object_or_404(ordenes_visibles(request.user), pk=pk)
    item = get_object_or_404(orden.items, pk=item_pk)
    try:
        if orden.quitar_item(item):
            messages.warning(request, "El detalle cambió, así que el presupuesto hay que enviarlo de nuevo.")
        messages.success(request, "Ítem quitado.")
    except ValidationError as e:
        _errores(request, e)
    return redirect(orden)


@login_required
@require_POST
def orden_estado(request, pk):
    orden = get_object_or_404(ordenes_visibles(request.user), pk=pk)
    form = CambioEstadoForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Revisá los datos del cambio de fase.")
        return redirect(orden)
    try:
        cambio = orden.cambiar_estado(form.cleaned_data["estado"], request.user, form.cleaned_data["comentario"])
    except ValidationError as e:
        _errores(request, e)
    else:
        messages.success(request, f"La orden pasó a «{cambio.get_estado_display()}».")
        if form.cleaned_data["notificar"]:
            notificaciones.notificar_estado(orden, cambio)
    return redirect(orden)


@login_required
@require_POST
def orden_presupuesto(request, pk):
    orden = get_object_or_404(ordenes_visibles(request.user), pk=pk)
    accion = request.POST.get("accion")
    try:
        if accion == "enviar":
            form = PresupuestoForm(request.POST, instance=orden)
            if form.is_valid():
                form.save()
            orden.enviar_presupuesto()
            enviado = notificaciones.notificar_presupuesto(orden)
            messages.success(request, "Presupuesto enviado." + (" Se avisó al cliente por WhatsApp." if enviado else
                                                              " Compartile el link de seguimiento para que lo apruebe."))
        elif accion in ("aprobar", "rechazar", "reabrir"):
            if not es_gestion(request.user):
                raise PermissionDenied
            if accion == "reabrir":
                orden.reabrir_presupuesto()
                messages.success(request, "Presupuesto reabierto: podés modificar los ítems y enviarlo de nuevo.")
            else:
                orden.responder_presupuesto(accion == "aprobar")
                messages.success(request, "Respuesta del cliente registrada.")
        else:
            return HttpResponseBadRequest("Acción desconocida")
    except ValidationError as e:
        _errores(request, e)
    return redirect(orden)


@gestion_requerida
@require_POST
def orden_pago_agregar(request, pk):
    orden = get_object_or_404(Orden.objects.prefetch_related("items", "pagos"), pk=pk)
    form = PagoForm(request.POST, instance=Pago(orden=orden, usuario=request.user))
    if form.is_valid():
        form.save()
        messages.success(request, "Pago registrado.")
        return redirect(orden)
    return render(request, "orden_detalle.html", _contexto_orden(request, orden, pago_form=form))


@login_required
def orden_imprimir(request, pk):
    orden = get_object_or_404(ordenes_visibles(request.user), pk=pk)
    return render(request, "orden_imprimir.html", {"orden": orden, "items": orden.items.all(), "qr": qr_svg(orden.url_publica)})


# ---------------------------------------------------------------- turnos
@login_required
def turno_lista(request):
    qs = Turno.objects.select_related("vehiculo__cliente")
    todos = request.GET.get("todos") == "1"
    if not todos:
        qs = qs.filter(fecha_hora__date__gte=timezone.localdate())
    filas = []
    for t in qs[:200]:
        acciones = []
        if es_gestion(request.user):
            if t.estado == Turno.Estado.PENDIENTE:
                acciones.append(("confirmado", "Confirmar"))
            if t.estado in Turno.ACTIVOS:
                acciones.append(("cancelado", "Cancelar"))
                if not t.orden_id:
                    acciones.append(("orden", "Recibir vehículo"))
        filas.append({"url": reverse("turno_editar", args=[t.pk]) if es_gestion(request.user) else None, "celdas": [
            f"{timezone.localtime(t.fecha_hora):%d/%m/%Y %H:%M}", f"{t.vehiculo.marca} {t.vehiculo.modelo} ({t.vehiculo.patente})",
            str(t.vehiculo.cliente), t.motivo, _badge(t.get_estado_display(), f"t-{t.estado}")],
            "turno": t if acciones else None, "acciones": acciones})
    extra = {"enlace": ("turno_lista", "Ver solo próximos" if todos else "Ver también los pasados", "" if todos else "?todos=1")}
    return _lista(request, "Turnos", ["Fecha y hora", "Vehículo", "Cliente", "Motivo", "Estado"], filas,
                  nuevo=("turno_crear", "Nuevo turno") if es_gestion(request.user) else None, buscar=False, extra=extra)


@gestion_requerida
def turno_crear(request):
    inicial = {k: request.GET[k] for k in ("vehiculo", "motivo") if request.GET.get(k)}
    form = TurnoForm(request.POST or None, initial=inicial)
    if request.method == "POST" and form.is_valid():
        turno = form.save()
        notificaciones.notificar_turno(turno)
        if request.GET.get("solicitud", "").isdigit():
            # save() y no update(): así se retira el aviso «a confirmar» del Google Calendar
            for pendiente in Solicitud.objects.filter(pk=request.GET["solicitud"]):
                pendiente.estado = Solicitud.Estado.ATENDIDA
                pendiente.save(update_fields=["estado"])
        messages.success(request, "Turno registrado.")
        return redirect("turno_lista")
    return render(request, "form.html", {"form": form, "titulo": "Nuevo turno", "volver": "turno_lista"})


@gestion_requerida
def turno_editar(request, pk):
    turno = get_object_or_404(Turno, pk=pk)
    return _guardar(request, TurnoForm, turno, "Editar turno", "turno_lista")


@gestion_requerida
@require_POST
def turno_accion(request, pk):
    turno = get_object_or_404(Turno, pk=pk)
    accion = request.POST.get("accion")
    if accion in ("confirmado", "cancelado"):
        turno.estado = accion
        turno.save(update_fields=["estado"])
        notificaciones.notificar_turno(turno)
        messages.success(request, f"Turno {turno.get_estado_display().lower()}.")
        return redirect("turno_lista")
    if accion == "orden":
        if turno.orden_id:
            return redirect(turno.orden)
        v = turno.vehiculo
        orden = Orden.objects.create(vehiculo=v, problema=turno.motivo, kilometraje_ingreso=v.kilometraje)
        turno.orden = orden
        turno.estado = Turno.Estado.CUMPLIDO
        turno.save(update_fields=["orden", "estado"])
        messages.success(request, f"Se creó la orden {orden.codigo} a partir del turno.")
        return redirect(orden)
    return HttpResponseBadRequest("Acción desconocida")


# ---------------------------------------------------------------- seguimiento público (sin login)
CODIGO_RE = re.compile(r"^(?:TLR-?)?([A-HJ-NP-Z2-9]{8})$")


def _normalizar_codigo(texto):
    limpio = re.sub(r"[\s]", "", (texto or "").upper())
    m = CODIGO_RE.match(limpio)
    return f"TLR-{m.group(1)}" if m else None


PEDIDO_RE = re.compile(r"^PED-?([A-HJ-NP-Z2-9]{8})$")


def _normalizar_pedido(texto):
    m = PEDIDO_RE.match(re.sub(r"\s", "", (texto or "").upper()))
    return f"PED-{m.group(1)}" if m else None


def seguimiento_buscar(request):
    error = None
    if request.method == "POST":
        if not limitar(request, "buscar", maximo=15):
            return render(request, "seguimiento_buscar.html", {"error": "Demasiados intentos. Esperá un minuto y probá de nuevo."}, status=429)
        pedido = _normalizar_pedido(request.POST.get("codigo"))
        if pedido and Pedido.objects.filter(codigo=pedido).exists():
            return redirect("pedido_detalle", codigo=pedido)
        codigo = _normalizar_codigo(request.POST.get("codigo"))
        if codigo and Orden.objects.filter(codigo=codigo).exists():
            return redirect("seguimiento_detalle", codigo=codigo)
        error = "No encontramos una reparación ni un pedido con ese código. Revisá que esté bien escrito."
    return render(request, "seguimiento_buscar.html", {"error": error})


def seguimiento_detalle(request, codigo):
    if not limitar(request, "detalle", maximo=60):
        return render(request, "seguimiento_buscar.html", {"error": "Demasiadas consultas. Esperá un minuto."}, status=429)
    codigo = _normalizar_codigo(codigo)
    orden = Orden.objects.select_related("vehiculo").prefetch_related("items", "cambios").filter(codigo=codigo).first() if codigo else None
    if not orden:
        return render(request, "seguimiento_buscar.html", {"error": "No encontramos una reparación con ese código."}, status=404)
    cambios = list(orden.cambios.all())
    return render(request, "seguimiento_detalle.html", {
        "orden": orden, "fases": orden.fases(cambios), "mensajes": [c for c in reversed(cambios) if c.comentario],
        "items": orden.items.all(), "publico": True,
        "ver_presupuesto": orden.presupuesto_estado != Orden.Presupuesto.NINGUNO,
    })


@require_POST
def seguimiento_presupuesto(request, codigo):
    if not limitar(request, "presupuesto", maximo=10):
        return HttpResponse("Demasiados intentos.", status=429)
    codigo = _normalizar_codigo(codigo)
    orden = get_object_or_404(Orden, codigo=codigo) if codigo else None
    if orden is None:
        return HttpResponse(status=404)
    accion = request.POST.get("accion")
    if accion not in ("aprobar", "rechazar"):
        return HttpResponseBadRequest("Acción desconocida")
    try:
        orden.responder_presupuesto(accion == "aprobar")
        messages.success(request, "¡Gracias! Registramos tu respuesta." if accion == "aprobar" else
                         "Registramos que no aceptás el presupuesto. Te vamos a contactar.")
    except ValidationError as e:
        _errores(request, e)
    return redirect("seguimiento_detalle", codigo=orden.codigo)


# ---------------------------------------------------------------- webhook de WhatsApp
@csrf_exempt
def whatsapp_webhook(request):
    if request.method == "GET":
        token = settings.WHATSAPP_VERIFY_TOKEN
        if (token and request.GET.get("hub.mode") == "subscribe"
                and hmac.compare_digest(request.GET.get("hub.verify_token", ""), token)):
            return HttpResponse(request.GET.get("hub.challenge", ""), content_type="text/plain")
        return HttpResponse(status=403)
    if request.method != "POST":
        return HttpResponse(status=405)
    if not firma_valida(request.body, request.headers.get("X-Hub-Signature-256")):
        return HttpResponse(status=403)
    try:
        datos = json.loads(request.body)
    except ValueError:
        return HttpResponseBadRequest("JSON inválido")
    for entrada in datos.get("entry", []):
        for cambio in entrada.get("changes", []):
            for msg in cambio.get("value", {}).get("messages", []):
                if msg.get("type") == "text":
                    origen = msg.get("from", "")
                    respuesta = bot.responder(origen, msg.get("text", {}).get("body", ""))
                    enviar_texto(origen, respuesta)
                elif msg.get("from"):
                    enviar_texto(msg["from"], "Por ahora solo puedo leer mensajes de texto.\n\n" + bot.menu())
    return HttpResponse("ok")


# ---------------------------------------------------------------- solicitudes del sitio público
@gestion_requerida
def solicitud_lista(request):
    qs = Solicitud.objects.all()
    if request.GET.get("todas") != "1":
        qs = qs.filter(estado=Solicitud.Estado.NUEVA)
    return render(request, "solicitudes.html", {"solicitudes": qs[:200], "todas": request.GET.get("todas") == "1"})


@gestion_requerida
@require_POST
def solicitud_accion(request, pk):
    solicitud = get_object_or_404(Solicitud, pk=pk)
    accion = request.POST.get("accion")
    if accion == "atendida":
        solicitud.estado = Solicitud.Estado.ATENDIDA
        solicitud.save(update_fields=["estado"])
        messages.success(request, "Solicitud marcada como atendida.")
        return redirect("solicitud_lista")
    if accion == "turno":
        # Busca o crea el cliente y el vehículo para dejar el turno listo de cargar
        cliente = Cliente.objects.filter(telefono=solicitud.telefono).first()
        if not cliente:
            nombre, _, apellido = solicitud.nombre.strip().partition(" ")
            cliente = Cliente.objects.create(nombre=nombre or "Sin nombre", apellido=apellido or "-",
                                             telefono=solicitud.telefono, email=solicitud.email)
        vehiculo = Vehiculo.objects.filter(patente=solicitud.patente).first() if solicitud.patente else None
        if not vehiculo and solicitud.patente:
            marca, _, modelo = (solicitud.vehiculo or "Sin dato").partition(" ")
            vehiculo = Vehiculo.objects.create(cliente=cliente, patente=solicitud.patente, marca=marca, modelo=modelo or "-")
        if not vehiculo:
            messages.error(request, "La solicitud no tiene patente: cargá el vehículo a mano.")
            return redirect("solicitud_lista")
        motivo = (solicitud.servicio or "Diagnóstico")[:200]
        return redirect(f"{reverse('turno_crear')}?vehiculo={vehiculo.pk}&motivo={motivo}&solicitud={solicitud.pk}")
    return HttpResponseBadRequest("Acción desconocida")
