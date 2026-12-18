"""Vuelve el sistema al estado de un respaldo. Antes hace un respaldo del estado actual, por si te arrepentís."""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections

from taller import respaldos


class Command(BaseCommand):
    help = "Restaura la base de datos, las fotos y los comprobantes desde un respaldo. Cerrá el sistema antes."

    def add_arguments(self, parser):
        parser.add_argument("archivo", nargs="?", help="Nombre del respaldo (o ruta completa). Sin nombre, lista los disponibles.")
        parser.add_argument("--si", action="store_true", help="Confirma que querés reemplazar los datos actuales.")

    def handle(self, *args, **o):
        if not o["archivo"]:
            self.stdout.write("Respaldos disponibles (usá: python manage.py restaurar NOMBRE --si):")
            for r in respaldos.listar():
                self.stdout.write(f"  {r['nombre']}  {r['fecha']:%d/%m/%Y %H:%M}  {r['tamano'] / 1024 / 1024:.1f} MB")
            return
        ruta = Path(o["archivo"])
        if not ruta.exists():
            ruta = respaldos.carpeta() / o["archivo"]
        if not ruta.exists():
            raise CommandError(f"No encuentro el respaldo {o['archivo']}.")
        ok, detalle = respaldos.verificar(ruta)
        if not ok:
            raise CommandError(f"Ese respaldo está dañado y no se puede usar: {detalle}")
        if not o["si"]:
            raise CommandError("Esto REEMPLAZA todos los datos actuales (clientes, órdenes, stock, fotos y comprobantes) por los "
                               f"de {ruta.name}.\nCerrá el sistema y volvé a correr el comando agregando --si para confirmar.")
        self.stdout.write("Haciendo un respaldo del estado actual antes de restaurar…")
        previo = respaldos.crear(motivo="antes de restaurar", prefijo="antes-de-restaurar", copiar_afuera=False)
        self.stdout.write(f"  guardado en {previo}")
        connections.close_all()
        try:
            respaldos.restaurar_en(ruta, settings.DATABASES["default"]["NAME"], settings.MEDIA_ROOT, settings.PRIVATE_MEDIA_ROOT)
        except respaldos.ErrorRespaldo as e:
            raise CommandError(str(e))
        self.stdout.write(self.style.SUCCESS(f"Listo: el sistema volvió al estado de {ruta.name}. Ya podés abrirlo de nuevo."))
        self.stdout.write(f"Si fue un error, podés volver atrás con: python manage.py restaurar {previo.name} --si")
