"""Manda un mail de prueba para verificar la configuración de correo (EMAIL_HOST, usuario, contraseña)."""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from taller import correo


class Command(BaseCommand):
    help = "Envía un mail de prueba a la dirección indicada."

    def add_arguments(self, parser):
        parser.add_argument("destino", help="Email al que se manda la prueba.")

    def handle(self, *args, **o):
        if not correo.configurado():
            self.stdout.write(self.style.WARNING("EMAIL_HOST está vacío: el mail se muestra en esta consola y NO sale de la compu."))
        if not correo.enviar(f"Prueba de correo · {settings.TALLER_NOMBRE}",
                             "Si te llegó este mail, el envío desde el sistema del taller funciona.", o["destino"]):
            raise CommandError("No se pudo enviar. Revisá EMAIL_HOST, EMAIL_PORT, el usuario y la contraseña (ver el error de arriba).")
        self.stdout.write(self.style.SUCCESS(f"Mail enviado a {o['destino']} desde {settings.DEFAULT_FROM_EMAIL}."))
