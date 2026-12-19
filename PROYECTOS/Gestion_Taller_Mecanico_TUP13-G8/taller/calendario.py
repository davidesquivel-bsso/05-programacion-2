"""Sincronización de turnos con el Google Calendar del taller.

Usa una cuenta de servicio de Google: el calendario del taller se comparte con el email de esa cuenta y el sistema
crea, mueve y borra los eventos solo. Si no hay credenciales configuradas no hace nada (modo apagado), así que el
resto del sistema funciona igual.

Un fallo de Google nunca rompe el guardado de un turno: se registra en el log y el turno queda guardado igual.
Para volver a enviar lo que haya quedado sin sincronizar: `python manage.py sincronizar_calendario`.
"""
import json
import logging
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote

from django.conf import settings
from django.urls import reverse
from django.utils import timezone

logger = logging.getLogger(__name__)

ALCANCE = ["https://www.googleapis.com/auth/calendar.events"]
API = "https://www.googleapis.com/calendar/v3/calendars/{cal}/events"
TIMEOUT = 8  # segundos; el guardado del turno espera como máximo esto

_sesion_cache = None


def configurado():
    return bool(settings.GOOGLE_CALENDAR_ID and (settings.GOOGLE_CREDENCIALES_JSON or settings.GOOGLE_CREDENCIALES_ARCHIVO))


def _sesion():
    """Sesión HTTP autenticada con la cuenta de servicio (se crea una vez y renueva el token sola)."""
    global _sesion_cache
    if _sesion_cache is None:
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2 import service_account

        if settings.GOOGLE_CREDENCIALES_JSON:
            credenciales = service_account.Credentials.from_service_account_info(
                json.loads(settings.GOOGLE_CREDENCIALES_JSON), scopes=ALCANCE)
        else:
            ruta = Path(settings.GOOGLE_CREDENCIALES_ARCHIVO)
            if not ruta.is_absolute():
                ruta = settings.BASE_DIR / ruta
            credenciales = service_account.Credentials.from_service_account_file(str(ruta), scopes=ALCANCE)
        _sesion_cache = AuthorizedSession(credenciales)
    return _sesion_cache


def _url(event_id=""):
    base = API.format(cal=quote(settings.GOOGLE_CALENDAR_ID, safe=""))
    return f"{base}/{quote(event_id, safe='')}" if event_id else base


# ---------------------------------------------------------------- operaciones sobre Google
def guardar_evento(cuerpo, event_id=""):
    """Crea el evento, o lo actualiza si ya existe (y lo vuelve a crear si lo borraron desde Google). Devuelve el id."""
    sesion = _sesion()
    if event_id:
        r = sesion.put(_url(event_id), json=cuerpo, timeout=TIMEOUT)
        if r.status_code not in (404, 410):
            r.raise_for_status()
            return r.json()["id"]
    r = sesion.post(_url(), json=cuerpo, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()["id"]


def borrar_evento(event_id):
    if not event_id:
        return
    r = _sesion().delete(_url(event_id), timeout=TIMEOUT)
    if r.status_code not in (404, 410):  # si ya no existe, mejor
        r.raise_for_status()


def explicar_error(error):
    """Traduce el error de Google a algo que se pueda resolver."""
    respuesta = getattr(error, "response", None)
    estado = getattr(respuesta, "status_code", None)
    if estado == 404:
        return ("Google no encontró el calendario. Revisá GOOGLE_CALENDAR_ID y que hayas compartido el calendario con el "
                "email de la cuenta de servicio, con permiso «Hacer cambios en eventos».")
    if estado == 403:
        return ("Google rechazó el acceso. Verificá que la API de Google Calendar esté habilitada en tu proyecto de Google "
                "Cloud y que el calendario esté compartido con la cuenta de servicio con permiso «Hacer cambios en eventos».")
    if estado == 401:
        return "Las credenciales de Google no son válidas. Descargá de nuevo el archivo JSON de la cuenta de servicio."
    if isinstance(error, FileNotFoundError):
        return f"No se encontró el archivo de credenciales ({settings.GOOGLE_CREDENCIALES_ARCHIVO})."
    if isinstance(error, (ValueError, KeyError)):
        return "El archivo de credenciales de Google está dañado o no es el JSON de una cuenta de servicio."
    return f"No se pudo hablar con Google Calendar: {error}"


# ---------------------------------------------------------------- armado de los eventos
def _guardar_id(objeto, event_id):
    # update() y no save(): así no se vuelve a disparar la señal ni se pisan otros cambios
    type(objeto).objects.filter(pk=objeto.pk).update(google_event_id=event_id)
    objeto.google_event_id = event_id


def cuerpo_turno(turno):
    inicio = timezone.localtime(turno.fecha_hora)
    fin = inicio + timedelta(minutes=settings.DURACION_TURNO_MIN)
    v = turno.vehiculo
    cliente = v.cliente
    prefijo = {"pendiente": "[Pendiente] ", "cumplido": "[Cumplido] "}.get(turno.estado, "")
    return {
        "summary": f"{prefijo}Turno: {v.marca} {v.modelo} ({v.patente}) - {cliente}",
        "description": "\n".join([
            f"Motivo: {turno.motivo}",
            f"Cliente: {cliente}",
            f"Teléfono: {cliente.telefono}",
            f"Vehículo: {v.marca} {v.modelo} {v.anio or ''}".strip(),
            f"Estado: {turno.get_estado_display()}",
            f"Panel: {settings.SITE_URL}{reverse('turno_editar', args=[turno.pk])}",
        ]),
        "start": {"dateTime": inicio.isoformat(), "timeZone": settings.TIME_ZONE},
        "end": {"dateTime": fin.isoformat(), "timeZone": settings.TIME_ZONE},
        "status": "confirmed" if turno.estado != "pendiente" else "tentative",
        "colorId": "5" if turno.estado == "pendiente" else "10",  # amarillo = por confirmar, verde = confirmado
        "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": 60}]},
        "extendedProperties": {"private": {"turno_id": str(turno.pk)}},
    }


def cuerpo_solicitud(solicitud):
    dia = solicitud.fecha_preferida
    return {
        "summary": f"A confirmar: {solicitud.nombre} - {solicitud.servicio or 'Diagnóstico'}",
        "description": "\n".join(filter(None, [
            "Pedido de turno desde el sitio web (todavía sin horario).",
            f"Teléfono: {solicitud.telefono}",
            f"Vehículo: {solicitud.vehiculo} {solicitud.patente}".strip() if (solicitud.vehiculo or solicitud.patente) else "",
            f"Mensaje: {solicitud.mensaje}" if solicitud.mensaje else "",
            f"Panel: {settings.SITE_URL}{reverse('solicitud_lista')}",
        ])),
        "start": {"date": dia.isoformat()},
        "end": {"date": (dia + timedelta(days=1)).isoformat()},
        "status": "tentative",
        "colorId": "5",
        "transparency": "transparent",  # no marca el día como ocupado
        "extendedProperties": {"private": {"solicitud_id": str(solicitud.pk)}},
    }


# ---------------------------------------------------------------- sincronización
def sincronizar_turno_estricto(turno):
    """Igual que sincronizar_turno, pero deja pasar los errores (lo usan los comandos de administración)."""
    if not configurado():
        return
    if turno.estado == "cancelado":
        if turno.google_event_id:
            borrar_evento(turno.google_event_id)
            _guardar_id(turno, "")
        return
    nuevo = guardar_evento(cuerpo_turno(turno), turno.google_event_id)
    if nuevo != turno.google_event_id:
        _guardar_id(turno, nuevo)


def sincronizar_solicitud_estricto(solicitud):
    if not configurado():
        return
    vigente = (solicitud.tipo == "turno" and solicitud.estado == "nueva" and solicitud.fecha_preferida
               and solicitud.fecha_preferida >= timezone.localdate())
    if not vigente:
        if solicitud.google_event_id:
            borrar_evento(solicitud.google_event_id)
            _guardar_id(solicitud, "")
        return
    nuevo = guardar_evento(cuerpo_solicitud(solicitud), solicitud.google_event_id)
    if nuevo != solicitud.google_event_id:
        _guardar_id(solicitud, nuevo)


def _sin_romper(funcion, objeto):
    try:
        funcion(objeto)
    except Exception as e:  # nunca debe impedir que se guarde el turno
        logger.warning("No se pudo sincronizar con Google Calendar (%s): %s", objeto, explicar_error(e))


def sincronizar_turno(turno):
    _sin_romper(sincronizar_turno_estricto, turno)


def sincronizar_solicitud(solicitud):
    _sin_romper(sincronizar_solicitud_estricto, solicitud)


def quitar_de_google(objeto):
    """Al borrar un turno o una solicitud, se borra su evento."""
    if not objeto.google_event_id or not configurado():
        return
    _sin_romper(lambda o: borrar_evento(o.google_event_id), objeto)
