from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from taller import calendario


class Command(BaseCommand):
    help = "Comprueba la conexión con Google Calendar: crea un evento de prueba y lo borra enseguida."

    def handle(self, *args, **opciones):
        if not calendario.configurado():
            raise CommandError(
                "Google Calendar no está configurado. Completá GOOGLE_CALENDAR_ID y GOOGLE_CREDENCIALES_ARCHIVO "
                "(o GOOGLE_CREDENCIALES_JSON) en el archivo .env. Mirá el README, sección «Google Calendar».")
        inicio = timezone.localtime() + timedelta(days=1)
        cuerpo = {
            "summary": "Prueba del sistema del taller (se borra sola)",
            "start": {"dateTime": inicio.isoformat(), "timeZone": settings.TIME_ZONE},
            "end": {"dateTime": (inicio + timedelta(minutes=15)).isoformat(), "timeZone": settings.TIME_ZONE},
        }
        try:
            event_id = calendario.guardar_evento(cuerpo)
            self.stdout.write(self.style.SUCCESS("Conexión correcta: se creó un evento de prueba en tu calendario."))
            calendario.borrar_evento(event_id)
            self.stdout.write("El evento de prueba se borró. Desde ahora los turnos se guardan solos en Google Calendar.")
        except Exception as e:
            raise CommandError(calendario.explicar_error(e))
