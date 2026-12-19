from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand
from django.utils import timezone

from taller.models import Cliente, ItemOrden, Orden, Repuesto, Servicio, Turno, Vehiculo


class Command(BaseCommand):
    help = "Crea los roles, usuarios de prueba y datos de ejemplo. Solo para desarrollo."

    def handle(self, *args, **opts):
        for nombre in ("Recepcion", "Mecanico"):
            Group.objects.get_or_create(name=nombre)
        usuarios = [("admin", "Administrador", None, True), ("recepcion", "Recepción", "Recepcion", False),
                    ("mecanico", "Mecánico", "Mecanico", False)]
        for username, nombre, grupo, superuser in usuarios:
            u, creado = User.objects.get_or_create(username=username, defaults={"first_name": nombre, "is_staff": superuser, "is_superuser": superuser})
            if creado:
                u.set_password("taller1234")
                u.save()
            if grupo:
                u.groups.add(Group.objects.get(name=grupo))

        if Cliente.objects.exists():
            self.stdout.write("Ya hay datos cargados; solo se aseguraron roles y usuarios.")
            return

        servicios = {n: Servicio.objects.create(nombre=n, precio_base=p, horas_estimadas=h) for n, p, h in [
            ("Cambio de aceite y filtro", 25000, 1), ("Alineación y balanceo", 30000, 1.5),
            ("Cambio de pastillas de freno", 40000, 2), ("Diagnóstico con scanner", 15000, 1)]}
        repuestos = {c: Repuesto.objects.create(codigo=c, nombre=n, proveedor=prov, stock=s, stock_minimo=m, precio_costo=pc, precio_venta=pv)
                     for c, n, prov, s, m, pc, pv in [
            ("ACE-5W30", "Aceite 5W30 (litro)", "Lubricantes SA", 20, 8, 6000, 9000),
            ("FIL-ACE-01", "Filtro de aceite", "Repuestos Norte", 6, 3, 3500, 5500),
            ("PAS-DEL-02", "Pastillas de freno delanteras", "Frenos del Sur", 1, 2, 18000, 28000)]}
        # Productos de la tienda de ejemplo: los mismos repuestos del taller más algunos extras
        for codigo, categoria, descripcion in [
                ("ACE-5W30", "aceites", "Aceite 5W30, presentación de un litro."),
                ("FIL-ACE-01", "filtros", "Filtro de aceite de repuesto."),
                ("PAS-DEL-02", "repuestos", "Juego de pastillas de freno delanteras.")]:
            Repuesto.objects.filter(codigo=codigo).update(en_tienda=True, categoria=categoria, descripcion=descripcion)
        for codigo, nombre, categoria, stock, costo, venta, descripcion in [
                ("CUB-175-65-14", "Cubierta 175/65 R14", "cubiertas", 12, 45000, 68000, "Medida 175/65 R14. Consultá por el colocado y balanceo."),
                ("BAT-12V-65", "Batería 12V 65Ah", "baterias", 5, 90000, 130000, "Batería de arranque de 12 V."),
                ("LIM-PAR-01", "Limpiaparabrisas (par)", "accesorios", 15, 6000, 11000, ""),
                ("REF-5050-1", "Refrigerante 50/50 (litro)", "aceites", 18, 2500, 4800, "Líquido refrigerante listo para usar.")]:
            Repuesto.objects.create(codigo=codigo, nombre=nombre, categoria=categoria, stock=stock, stock_minimo=3, precio_costo=costo,
                                    precio_venta=venta, descripcion=descripcion, en_tienda=True)
        mec = User.objects.get(username="mecanico")
        datos = [("Lucía", "Fernández", "5491122334455", "AB123CD", "Volkswagen", "Gol Trend", 2016, 98500),
                 ("Martín", "Gómez", "5491155667788", "AC456EF", "Ford", "Focus", 2019, 54200)]
        vehiculos = []
        for n, a, t, pat, marca, modelo, anio, km in datos:
            c = Cliente.objects.create(nombre=n, apellido=a, telefono=t)
            vehiculos.append(Vehiculo.objects.create(cliente=c, patente=pat, marca=marca, modelo=modelo, anio=anio, kilometraje=km))

        o1 = Orden.objects.create(vehiculo=vehiculos[0], mecanico=mec, problema="Service de los 100.000 km",
                                  kilometraje_ingreso=98500, fecha_estimada=timezone.localdate() + timedelta(days=2))
        o1.agregar_item(ItemOrden(tipo="servicio", servicio=servicios["Cambio de aceite y filtro"]))
        o1.agregar_item(ItemOrden(tipo="repuesto", repuesto=repuestos["ACE-5W30"], cantidad=4))
        o1.agregar_item(ItemOrden(tipo="repuesto", repuesto=repuestos["FIL-ACE-01"], cantidad=1))
        o1.enviar_presupuesto()
        o1.responder_presupuesto(True)
        o1.cambiar_estado("repuestos", mec, "Estamos reuniendo los repuestos.")
        o1.cambiar_estado("reparacion", mec, "Arrancamos con el trabajo.")

        o2 = Orden.objects.create(vehiculo=vehiculos[1], problema="Ruido al frenar", kilometraje_ingreso=54200)
        o2.agregar_item(ItemOrden(tipo="servicio", servicio=servicios["Diagnóstico con scanner"]))

        manana = (timezone.localtime() + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
        while manana.weekday() not in (0, 1, 2, 3, 4):
            manana += timedelta(days=1)
        Turno.objects.create(vehiculo=vehiculos[1], fecha_hora=manana, motivo="Cambio de pastillas", estado="confirmado")

        self.stdout.write(self.style.SUCCESS("Datos de ejemplo cargados."))
        self.stdout.write("Usuarios: admin / recepcion / mecanico — contraseña: taller1234 (cambiala fuera de desarrollo)")
        self.stdout.write(f"Código de seguimiento de ejemplo: {o1.codigo}")
