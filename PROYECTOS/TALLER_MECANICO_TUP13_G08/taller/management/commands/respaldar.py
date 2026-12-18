"""Hace un respaldo de la base de datos, las fotos y los comprobantes. Pensado para correrlo todos los días."""
from django.core.management.base import BaseCommand, CommandError

from taller import respaldos


class Command(BaseCommand):
    help = "Hace un respaldo (.zip) de la base de datos, las fotos de productos y los comprobantes."

    def add_arguments(self, parser):
        parser.add_argument("--silencioso", action="store_true", help="No imprime nada si sale bien (para tareas programadas).")
        parser.add_argument("--listar", action="store_true", help="Muestra los respaldos existentes y no hace uno nuevo.")

    def handle(self, *args, **o):
        if o["listar"]:
            for r in respaldos.listar():
                self.stdout.write(f"{r['nombre']}  {r['fecha']:%d/%m/%Y %H:%M}  {r['tamano'] / 1024 / 1024:.1f} MB")
            return
        try:
            ruta = respaldos.crear(motivo="programado" if o["silencioso"] else "manual")
        except respaldos.ErrorRespaldo as e:
            respaldos._guardar_estado(error=str(e)[:300], error_en=respaldos._ahora_local().isoformat(timespec="seconds"))
            raise CommandError(str(e))
        if not o["silencioso"]:
            self.stdout.write(self.style.SUCCESS(f"Respaldo listo: {ruta} ({ruta.stat().st_size / 1024 / 1024:.1f} MB)"))
            e = respaldos.estado()
            if e.get("copia_error"):
                self.stdout.write(self.style.WARNING(e["copia_error"]))
            elif respaldos.carpeta_copia():
                self.stdout.write(f"Segunda copia en {respaldos.carpeta_copia()}")
