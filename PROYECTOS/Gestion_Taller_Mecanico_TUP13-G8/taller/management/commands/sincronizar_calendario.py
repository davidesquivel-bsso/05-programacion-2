from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from taller import calendario
from taller.models import Solicitud, Turno


class Command(BaseCommand):
    help = ("Envía a Google Calendar los turnos próximos (y pedidos de turno del sitio) que todavía no estén sincronizados, "
            "y actualiza los que ya lo están. Sirve para cargar los turnos existentes la primera vez.")

    def handle(self, *args, **opciones):
        if not calendario.configurado():
            raise CommandError("Google Calendar no está configurado. Mirá el README, sección «Google Calendar».")
        ok = fallos = 0
        turnos = Turno.objects.filter(estado__in=Turno.ACTIVOS, fecha_hora__gte=timezone.now()).select_related("vehiculo__cliente")
        solicitudes = Solicitud.objects.filter(tipo=Solicitud.Tipo.TURNO, estado=Solicitud.Estado.NUEVA,
                                               fecha_preferida__gte=timezone.localdate())
        for objeto, funcion in [(t, calendario.sincronizar_turno_estricto) for t in turnos] + \
                               [(s, calendario.sincronizar_solicitud_estricto) for s in solicitudes]:
            try:
                funcion(objeto)
                ok += 1
            except Exception as e:
                fallos += 1
                self.stderr.write(f"{objeto}: {calendario.explicar_error(e)}")
        self.stdout.write(self.style.SUCCESS(f"Sincronizados: {ok}.") + (f" Con error: {fallos}." if fallos else ""))
