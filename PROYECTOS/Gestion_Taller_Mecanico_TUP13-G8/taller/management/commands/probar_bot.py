from django.core.management.base import BaseCommand

from taller import bot


class Command(BaseCommand):
    help = "Prueba el bot sin WhatsApp. Ejemplo: python manage.py probar_bot 'hola' --telefono 5491122334455"

    def add_arguments(self, parser):
        parser.add_argument("texto")
        parser.add_argument("--telefono", default="")

    def handle(self, *args, **opts):
        self.stdout.write(bot.responder(opts["telefono"], opts["texto"]))
