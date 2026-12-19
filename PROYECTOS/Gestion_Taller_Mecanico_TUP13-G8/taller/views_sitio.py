"""Sitio público del taller (sin login)."""
from django.conf import settings
from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render

from .forms import SolicitudForm
from .models import Repuesto, Solicitud
from .sitio import POR_QUE_ELEGIRNOS, SERVICIOS, SERVICIOS_POR_SLUG, VENTAJAS
from .utils import limitar


def inicio(request):
    destacados = Repuesto.objects.filter(en_tienda=True, stock__gt=0).order_by("-id")[:4] if settings.TIENDA_ACTIVA else []
    return render(request, "sitio/inicio.html", {"servicios": SERVICIOS, "ventajas": VENTAJAS, "destacados": destacados})


def nosotros(request):
    return render(request, "sitio/nosotros.html", {"razones": POR_QUE_ELEGIRNOS})


def servicios(request):
    return render(request, "sitio/servicios.html", {"servicios": SERVICIOS})


def servicio_detalle(request, slug):
    servicio = SERVICIOS_POR_SLUG.get(slug)
    if not servicio:
        raise Http404
    return render(request, "sitio/servicio_detalle.html", {"servicio": servicio, "servicios": SERVICIOS})


def _procesar(request, consulta, destino, plantilla, contexto=None):
    inicial = {}
    if not consulta and request.GET.get("servicio"):
        inicial["servicio"] = request.GET["servicio"]
    form = SolicitudForm(request.POST or None, consulta=consulta, initial=inicial)
    if request.method == "POST":
        if not limitar(request, "solicitud", maximo=5, ventana=600):
            messages.error(request, "Enviaste varios pedidos seguidos. Esperá unos minutos o llamanos por teléfono.")
        elif form.is_valid():
            solicitud = form.save(commit=False)
            solicitud.tipo = Solicitud.Tipo.CONSULTA if consulta else Solicitud.Tipo.TURNO
            solicitud.save()
            messages.success(request, "¡Recibimos tu pedido! Te vamos a contactar para confirmarlo." if not consulta
                             else "¡Gracias por escribirnos! Te respondemos a la brevedad.")
            return redirect(destino)
    ctx = {"form": form}
    ctx.update(contexto or {})
    return render(request, plantilla, ctx)


def contacto(request):
    return _procesar(request, True, "contacto", "sitio/contacto.html")


def pedir_turno(request):
    return _procesar(request, False, "pedir_turno", "sitio/turno.html")
