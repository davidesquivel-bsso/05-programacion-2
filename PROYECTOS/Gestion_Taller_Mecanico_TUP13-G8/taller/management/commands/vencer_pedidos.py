from django.conf import settings
from django.core.management.base import BaseCommand

from taller.tienda import vencer_pedidos


class Command(BaseCommand):
    help = ("Cancela los pedidos de la tienda que siguen sin pagar pasados unos días y devuelve su stock. "
            "Pensado para correr una vez por día (cron / tarea programada).")

    def add_arguments(self, parser):
        parser.add_argument("--dias", type=int, default=settings.TIENDA_DIAS_RESERVA,
                            help="Antigüedad mínima en días (por defecto TIENDA_DIAS_RESERVA)")

    def handle(self, *args, **opciones):
        n = vencer_pedidos(opciones["dias"])
        self.stdout.write(self.style.SUCCESS(f"Pedidos vencidos y cancelados: {n}."))
