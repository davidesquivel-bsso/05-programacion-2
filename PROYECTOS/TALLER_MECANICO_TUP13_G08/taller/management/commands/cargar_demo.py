from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone

from taller.models import Cliente, Gasto, Ingreso, ItemCompra, ItemOrden, OrdenCompra, Proveedor, Orden, Pago, PerfilCliente, Repuesto, Servicio, Turno, Vehiculo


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

        servicios = {n: Servicio.objects.create(nombre=n, precio_base=p, horas_estimadas=h, tipo=t) for n, p, h, t in [
            ("Cambio de aceite y filtro", 25000, 1, "mantenimiento"), ("Alineación y balanceo", 30000, 1.5, "mantenimiento"),
            ("Cambio de pastillas de freno", 40000, 2, "reparacion"), ("Diagnóstico con scanner", 15000, 1, "reparacion")]}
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

        # Historial de ejemplo de Lucía (trabajos viejos ya terminados y pagos) y su cuenta de cliente
        hoy = timezone.now()
        for dias, km, problema, item_serv, pago in [
                (400, 82000, "Service de los 80.000 km", "Cambio de aceite y filtro", 25000),
                (230, 90500, "Alineación y balanceo por vibración", "Alineación y balanceo", 30000),
                (120, 94000, "Ruido al frenar", "Cambio de pastillas de freno", 40000)]:
            viejo = Orden.objects.create(vehiculo=vehiculos[0], problema=problema, kilometraje_ingreso=km)
            viejo.agregar_item(ItemOrden(tipo="servicio", servicio=servicios[item_serv]))
            fecha = hoy - timedelta(days=dias)
            Orden.objects.filter(pk=viejo.pk).update(estado="finalizado", fecha_ingreso=fecha, fecha_finalizacion=fecha,
                                                     presupuesto_estado="aprobado", stock_descontado=True)
            Pago.objects.create(orden=viejo, monto=pago, concepto="saldo", fecha=fecha)
        u = User.objects.create_user("lucia@example.com", "lucia@example.com", "taller1234",
                                     first_name="Lucía", last_name="Fernández")
        PerfilCliente.objects.create(user=u, cliente=vehiculos[0].cliente)
        Ingreso.registrar([(repuestos["ACE-5W30"], 12, Decimal("6000")), (repuestos["FIL-ACE-01"], 6, Decimal("3500"))],
                          usuario=User.objects.get(username="recepcion"), proveedor="Lubricantes SA", remito="0001-00004512")

        # Proveedores, una orden de compra en borrador y algunos gastos de ejemplo
        for nombre in sorted({r.proveedor for r in repuestos.values() if r.proveedor} | {"Lubricantes SA"}):
            Proveedor.objects.get_or_create(nombre=nombre, defaults={"email": "ventas@" + "".join(c for c in nombre.lower() if c.isalnum()) + ".example"})
        orden_compra = OrdenCompra.objects.create(proveedor=Proveedor.objects.get(nombre="Lubricantes SA"),
                                                  usuario=User.objects.get(username="recepcion"))
        ItemCompra.objects.create(orden=orden_compra, repuesto=repuestos["ACE-5W30"], cantidad=24, costo_unitario=Decimal("6000"))
        hoy = timezone.localdate()
        for dias, cat, desc, monto, metodo in ((0, "servicios", "Factura de luz", "38500", "transferencia"),
                                               (0, "vehiculos", "Combustible camioneta", "21000", "efectivo"),
                                               (3, "alquiler", "Alquiler del local", "320000", "transferencia"),
                                               (5, "herramientas", "Juego de llaves", "64000", "debito")):
            Gasto.objects.create(fecha=hoy - timedelta(days=dias), categoria=cat, descripcion=desc, monto=Decimal(monto), metodo=metodo,
                                 usuario=User.objects.get(username="recepcion"))

        call_command("cargar_fotos_tienda", stdout=self.stdout)
        self.stdout.write(self.style.SUCCESS("Datos de ejemplo cargados."))
        self.stdout.write("Usuarios: admin / recepcion / mecanico — contraseña: taller1234 (cambiala fuera de desarrollo)")
        self.stdout.write(f"Código de seguimiento de ejemplo: {o1.codigo}")
        self.stdout.write("Cuenta de cliente de ejemplo: lucia@example.com — contraseña: taller1234 (en /cuenta/ingresar/)")
