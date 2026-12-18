"""Carga en la tienda los productos de ejemplo con sus fotos (se puede correr varias veces)."""
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand

from taller.models import Repuesto

CARPETA = Path(__file__).resolve().parents[2] / "datos_demo" / "productos"

# codigo, foto, nombre, categoria, stock, costo, venta, descripcion
PRODUCTOS = [
    ("PAS-DEL-02", "pastillas-mopar.jpg", "Pastillas de freno delanteras Mopar", "repuestos", 8, 18000, 28000,
     "Juego de pastillas de freno delanteras Mopar, en su caja original."),
    ("LIM-PAR-01", "limpiaparabrisas-bosch.jpg", "Limpiaparabrisas Bosch Aerofit (par)", "accesorios", 15, 6000, 11000,
     "Par de escobillas Bosch Aerofit, de goma plana. Consultá la medida para tu auto."),
    ("FIL-ACE-01", "filtro-fram.jpg", "Filtro de aceite Fram PH12005", "filtros", 10, 3500, 5500,
     "Filtro de aceite Fram modelo PH12005. Consultanos si te sirve para tu vehículo."),
    ("CUB-175-65-14", "cubierta.jpg", "Cubierta 175/65 R14", "cubiertas", 12, 45000, 68000,
     "Medida 175/65 R14. Consultá por el colocado y balanceo."),
    ("ACE-MOB-5W30-4L", "aceite-mobil.jpg", "Aceite Mobil Super 5W30 sintético 4 L", "aceites", 10, 32000, 46000,
     "Aceite sintético Mobil Super 5W-30 ACEA C2/C3, bidón de 4 litros. Apto para motores nafteros y diésel."),
    ("BAT-12V-65", "bateria-enerbox.jpg", "Batería EnerBox 12V", "baterias", 5, 90000, 130000,
     "Batería de arranque libre de mantenimiento. Consultá por la colocación."),
]


class Command(BaseCommand):
    help = "Carga productos de la tienda con sus fotos. No pisa los que ya tienen foto."

    def handle(self, *args, **opciones):
        creados = actualizados = 0
        for codigo, foto, nombre, categoria, stock, costo, venta, desc in PRODUCTOS:
            archivo = CARPETA / foto
            if not archivo.exists():
                self.stderr.write(f"Falta la foto {archivo}")
                continue
            r = Repuesto.objects.filter(codigo=codigo).first()
            if r and r.imagen:
                continue  # ya tiene foto: no se toca lo que cargó el usuario
            if not r:
                r = Repuesto(codigo=codigo, stock=stock, stock_minimo=3, precio_costo=costo, precio_venta=venta)
                creados += 1
            else:
                actualizados += 1
            r.nombre, r.categoria, r.descripcion, r.en_tienda = nombre, categoria, desc, True
            r.imagen.save(foto, ContentFile(archivo.read_bytes()), save=False)
            r.save()
        self.stdout.write(f"Productos con foto: {creados} nuevos, {actualizados} actualizados.")
