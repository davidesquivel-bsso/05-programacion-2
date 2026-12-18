from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from taller import arca, facturacion


class Command(BaseCommand):
    help = "Verifica la configuración de ARCA, la autenticación y la conexión (no emite ningún comprobante)."

    def handle(self, *args, **o):
        self.stdout.write(f"Entorno: {arca.entorno()}   CUIT: {settings.ARCA_CUIT or '-'}   Punto de venta: {settings.ARCA_PUNTO_VENTA}")
        if not arca.es_real():
            self.stdout.write("Modo simulado: no hay conexión que probar. Para probar contra ARCA poné ARCA_ENTORNO=homologacion.")
            return
        problemas = arca.verificar_configuracion()
        if problemas:
            raise CommandError("Configuración incompleta:\n - " + "\n - ".join(problemas))
        try:
            s = arca.estado_servidores()
            self.stdout.write(f"Servidores: app={s['app']} db={s['db']} auth={s['auth']}")
            arca.ticket("wsfe")
            self.stdout.write(self.style.SUCCESS("Autenticación (WSAA) correcta."))
            tipo = 11 if facturacion.es_monotributo() else 6
            n = arca.ultimo_autorizado(tipo, settings.ARCA_PUNTO_VENTA)
            self.stdout.write(self.style.SUCCESS(f"Último comprobante tipo {tipo} en el punto de venta {settings.ARCA_PUNTO_VENTA}: {n}"))
        except arca.ArcaError as e:
            raise CommandError(str(e))
