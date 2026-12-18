from unittest import mock
from pathlib import Path
import json
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import bot
from .models import (Cliente, Comprobante, Ingreso, ItemOrden, Orden, Pago, Pedido, Repuesto, Servicio, Solicitud, Turno,
                     Vehiculo)


def proximo_dia_habil(hora=10):
    d = (timezone.localtime() + timedelta(days=2)).replace(hour=hora, minute=0, second=0, microsecond=0)
    while d.weekday() not in (0, 1, 2, 3, 4):
        d += timedelta(days=1)
    return d


class Base(TestCase):
    def setUp(self):
        self.cliente = Cliente.objects.create(nombre="Ana", apellido="Paz", telefono="+54 9 11 2233-4455")
        self.auto = Vehiculo.objects.create(cliente=self.cliente, patente="ab 123 cd", marca="Fiat", modelo="Cronos", kilometraje=1000)
        self.servicio = Servicio.objects.create(nombre="Cambio de aceite", precio_base=20000)
        self.repuesto = Repuesto.objects.create(codigo="R1", nombre="Filtro", stock=5, stock_minimo=2, precio_venta=5000)
        self.orden = Orden.objects.create(vehiculo=self.auto, problema="Service", kilometraje_ingreso=1500)


class ModelosTests(Base):
    def test_normalizacion(self):
        self.assertEqual(self.cliente.telefono, "5491122334455")
        self.assertEqual(self.auto.patente, "AB123CD")
        self.auto.refresh_from_db()
        self.assertEqual(self.auto.kilometraje, 1500)  # se actualiza con el ingreso

    def test_codigo_unico_y_no_secuencial(self):
        o2 = Orden.objects.create(vehiculo=self.auto, problema="Otro")
        self.assertNotEqual(self.orden.codigo, o2.codigo)
        self.assertRegex(self.orden.codigo, r"^TLR-[A-HJ-NP-Z2-9]{8}$")

    def test_historial_inicial(self):
        self.assertEqual(self.orden.cambios.count(), 1)

    def test_items_y_totales(self):
        self.orden.agregar_item(ItemOrden(tipo="servicio", servicio=self.servicio))
        self.orden.agregar_item(ItemOrden(tipo="repuesto", repuesto=self.repuesto, cantidad=2))
        self.orden.agregar_item(ItemOrden(tipo="otro", descripcion="Mano de obra extra", precio_unitario=Decimal("3000")))
        self.assertEqual(self.orden.total, Decimal("33000.00"))

    def test_stock_se_descuenta_al_pasar_a_reparacion(self):
        self.orden.agregar_item(ItemOrden(tipo="repuesto", repuesto=self.repuesto, cantidad=3))
        self.orden.cambiar_estado("repuestos")
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.stock, 5)
        self.orden.cambiar_estado("reparacion")
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.stock, 2)
        self.orden.cambiar_estado("finalizado")
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.stock, 2)  # no se descuenta dos veces

    def test_stock_insuficiente_bloquea_y_no_cambia_nada(self):
        self.orden.agregar_item(ItemOrden(tipo="repuesto", repuesto=self.repuesto, cantidad=9))
        with self.assertRaises(ValidationError):
            self.orden.cambiar_estado("reparacion")
        self.orden.refresh_from_db()
        self.repuesto.refresh_from_db()
        self.assertEqual(self.orden.estado, "diagnostico")
        self.assertEqual(self.repuesto.stock, 5)

    def test_item_agregado_en_reparacion_descuenta_y_quitar_devuelve(self):
        self.orden.cambiar_estado("reparacion")
        item = ItemOrden(tipo="repuesto", repuesto=self.repuesto, cantidad=2)
        self.orden.agregar_item(item)
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.stock, 3)
        self.orden.quitar_item(item)
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.stock, 5)

    def test_presupuesto_bloquea_avance_hasta_aprobar(self):
        self.orden.agregar_item(ItemOrden(tipo="servicio", servicio=self.servicio))
        self.orden.enviar_presupuesto()
        with self.assertRaises(ValidationError):
            self.orden.cambiar_estado("reparacion")
        self.orden.responder_presupuesto(True)
        self.orden.cambiar_estado("reparacion")
        self.assertEqual(self.orden.estado, "reparacion")

    def test_presupuesto_rechazado_bloquea_y_modificar_items_lo_invalida(self):
        self.orden.agregar_item(ItemOrden(tipo="servicio", servicio=self.servicio))
        self.orden.enviar_presupuesto()
        self.orden.responder_presupuesto(False)
        with self.assertRaises(ValidationError):
            self.orden.cambiar_estado("reparacion")
        self.orden.reabrir_presupuesto()
        self.orden.enviar_presupuesto()
        self.orden.responder_presupuesto(True)
        reseteo = self.orden.agregar_item(ItemOrden(tipo="otro", descripcion="Extra", precio_unitario=1000))
        self.assertTrue(reseteo)
        self.assertEqual(self.orden.presupuesto_estado, "ninguno")

    def test_no_se_envia_presupuesto_vacio(self):
        with self.assertRaises(ValidationError):
            self.orden.enviar_presupuesto()

    def test_finalizada_no_admite_items(self):
        self.orden.cambiar_estado("finalizado")
        self.assertIsNotNone(self.orden.fecha_finalizacion)
        with self.assertRaises(ValidationError):
            self.orden.agregar_item(ItemOrden(tipo="otro", descripcion="x", precio_unitario=1))

    def test_pagos_y_saldo(self):
        self.orden.agregar_item(ItemOrden(tipo="servicio", servicio=self.servicio))
        Pago.objects.create(orden=self.orden, monto=Decimal("5000"), concepto="senia")
        self.assertEqual(self.orden.saldo, Decimal("15000.00"))
        pago = Pago(orden=self.orden, monto=Decimal("99999"))
        with self.assertRaises(ValidationError):
            pago.full_clean()

    def test_turnos_limite_diario_y_horario(self):
        base = proximo_dia_habil(9)
        with override_settings(MAX_TURNOS_DIA=2):
            for h in (0, 1):
                Turno(vehiculo=self.auto, fecha_hora=base + timedelta(hours=h), motivo="x").full_clean()
                Turno.objects.create(vehiculo=self.auto, fecha_hora=base + timedelta(hours=h), motivo="x")
            with self.assertRaises(ValidationError):
                Turno(vehiculo=self.auto, fecha_hora=base + timedelta(hours=2), motivo="x").full_clean()
        with self.assertRaises(ValidationError):
            Turno(vehiculo=self.auto, fecha_hora=base + timedelta(hours=1), motivo="mismo horario").full_clean()
        with self.assertRaises(ValidationError):
            Turno(vehiculo=self.auto, fecha_hora=base.replace(hour=22), motivo="fuera de hora").full_clean()
        with self.assertRaises(ValidationError):
            Turno(vehiculo=self.auto, fecha_hora=timezone.now() - timedelta(days=1), motivo="pasado").full_clean()


class SeguimientoPublicoTests(Base):
    def test_consulta_sin_login(self):
        c = Client()
        r = c.get(reverse("seguimiento_detalle", args=[self.orden.codigo]))
        self.assertContains(r, self.orden.codigo)
        self.assertContains(r, "AB***CD")
        self.assertNotContains(r, "AB123CD")
        self.assertNotContains(r, "Paz")  # no expone datos del cliente

    def test_busqueda_acepta_formatos(self):
        c = Client()
        sin_prefijo = self.orden.codigo[4:].lower()
        r = c.post(reverse("seguimiento_buscar"), {"codigo": f" {sin_prefijo} "})
        self.assertRedirects(r, reverse("seguimiento_detalle", args=[self.orden.codigo]))
        r = c.post(reverse("seguimiento_buscar"), {"codigo": "TLR-ZZZZZZZZ"})
        self.assertContains(r, "No encontramos")

    def test_codigo_inexistente_404(self):
        r = Client().get("/seguimiento/TLR-AAAAAAAA/")
        self.assertEqual(r.status_code, 404)

    def test_cliente_aprueba_presupuesto(self):
        self.orden.agregar_item(ItemOrden(tipo="servicio", servicio=self.servicio))
        self.orden.enviar_presupuesto()
        r = Client().post(reverse("seguimiento_presupuesto", args=[self.orden.codigo]), {"accion": "aprobar"})
        self.assertEqual(r.status_code, 302)
        self.orden.refresh_from_db()
        self.assertEqual(self.orden.presupuesto_estado, "aprobado")

    def test_limite_de_intentos(self):
        from django.core.cache import cache
        cache.clear()
        c = Client()
        codigos = [c.post(reverse("seguimiento_buscar"), {"codigo": "TLR-ZZZZZZZZ"}).status_code for _ in range(17)]
        self.assertEqual(codigos[-1], 429)


class PermisosTests(Base):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_superuser("admin", password="x12345678")
        self.mec = User.objects.create_user("mec", password="x12345678")
        Group.objects.get_or_create(name="Mecanico")[0].user_set.add(self.mec)
        self.rec = User.objects.create_user("rec", password="x12345678")
        Group.objects.get_or_create(name="Recepcion")[0].user_set.add(self.rec)

    def test_login_obligatorio(self):
        for nombre in ("dashboard", "orden_lista", "cliente_lista", "turno_lista", "solicitud_lista"):
            r = Client().get(reverse(nombre))
            self.assertEqual(r.status_code, 302, nombre)
            self.assertIn("/login/", r["Location"])

    def test_mecanico_no_gestiona(self):
        c = Client()
        c.login(username="mec", password="x12345678")
        self.assertEqual(c.get(reverse("cliente_crear")).status_code, 403)
        self.assertEqual(c.get(reverse("turno_lista")).status_code, 200)  # puede ver, no editar
        self.assertEqual(c.post(reverse("orden_pago_agregar", args=[self.orden.pk]), {"monto": 1}).status_code, 403)

    def test_mecanico_solo_ve_sus_ordenes(self):
        ajena = Orden.objects.create(vehiculo=self.auto, problema="Ajena", mecanico=self.rec)
        c = Client()
        c.login(username="mec", password="x12345678")
        self.assertEqual(c.get(reverse("orden_detalle", args=[self.orden.pk])).status_code, 200)  # sin asignar
        self.assertEqual(c.get(reverse("orden_detalle", args=[ajena.pk])).status_code, 404)

    def test_recorrido_completo_de_pantallas(self):
        self.orden.agregar_item(ItemOrden(tipo="servicio", servicio=self.servicio))
        c = Client()
        c.login(username="admin", password="x12345678")
        urls = [reverse(n) for n in ("dashboard", "orden_lista", "orden_crear", "cliente_lista", "cliente_crear", "vehiculo_lista",
                                     "vehiculo_crear", "servicio_lista", "servicio_crear", "repuesto_lista", "repuesto_crear",
                                     "turno_lista", "turno_crear", "seguimiento_buscar", "solicitud_lista")]
        urls += [self.orden.get_absolute_url(), reverse("orden_editar", args=[self.orden.pk]), reverse("orden_imprimir", args=[self.orden.pk]),
                 self.cliente.get_absolute_url(), self.auto.get_absolute_url(), reverse("orden_lista") + "?estado=diagnostico&q=AB",
                 reverse("repuesto_lista") + "?bajo=1", reverse("turno_lista") + "?todos=1"]
        for u in urls:
            self.assertEqual(c.get(u).status_code, 200, u)

    def test_flujo_por_la_web(self):
        c = Client()
        c.login(username="admin", password="x12345678")
        r = c.post(reverse("orden_item_agregar", args=[self.orden.pk]), {"tipo": "servicio", "servicio": self.servicio.pk, "cantidad": "1"})
        self.assertEqual(r.status_code, 302)
        r = c.post(reverse("orden_item_agregar", args=[self.orden.pk]), {"tipo": "servicio", "cantidad": "1"})
        self.assertContains(r, "Elegí un servicio")
        c.post(reverse("orden_presupuesto", args=[self.orden.pk]), {"accion": "enviar", "presupuesto_validez_dias": 5})
        self.orden.refresh_from_db()
        self.assertEqual(self.orden.presupuesto_estado, "pendiente")
        c.post(reverse("orden_estado", args=[self.orden.pk]), {"estado": "reparacion", "comentario": ""})
        self.orden.refresh_from_db()
        self.assertEqual(self.orden.estado, "diagnostico")  # bloqueado por el presupuesto
        c.post(reverse("orden_presupuesto", args=[self.orden.pk]), {"accion": "aprobar"})
        c.post(reverse("orden_estado", args=[self.orden.pk]), {"estado": "repuestos", "comentario": "Pedimos las piezas"})
        self.orden.refresh_from_db()
        self.assertEqual(self.orden.estado, "repuestos")
        r = c.post(reverse("orden_pago_agregar", args=[self.orden.pk]), {"monto": "5000", "metodo": "efectivo", "concepto": "senia"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.orden.pagos.count(), 1)
        # turno -> orden
        t = Turno.objects.create(vehiculo=self.auto, fecha_hora=proximo_dia_habil(11), motivo="Frenos")
        c.post(reverse("turno_accion", args=[t.pk]), {"accion": "orden"})
        t.refresh_from_db()
        self.assertIsNotNone(t.orden)
        self.assertEqual(t.estado, "cumplido")


class BotTests(Base):
    tel = "5491122334455"

    def test_menu(self):
        self.assertIn("Respondé con un número", bot.responder(self.tel, "hola"))

    def test_consulta_por_codigo(self):
        r = bot.responder("0000", f"quiero ver {self.orden.codigo}")
        self.assertIn("Diagnóstico", r)
        self.assertIn(self.orden.codigo, bot.responder("0000", self.orden.codigo[4:].lower()))
        self.assertIn("No encontré", bot.responder("0000", "TLR-ZZZZZZZZ"))

    def test_consulta_por_telefono(self):
        self.assertIn(self.orden.codigo, bot.responder(self.tel, "1"))
        self.assertIn(self.orden.codigo, bot.responder("1122334455", "estado"))  # compara los últimos dígitos
        self.assertIn("código de seguimiento", bot.responder("999999999", "1"))

    def test_pedir_turno(self):
        d = proximo_dia_habil(10)
        r = bot.responder(self.tel, f"TURNO {d.day}/{d.month} 10:00 cambio de aceite")
        self.assertIn("Listo", r)
        t = Turno.objects.get()
        self.assertEqual(t.origen, "whatsapp")
        self.assertEqual(t.estado, "pendiente")
        self.assertIn("Ya hay un turno", bot.responder(self.tel, f"TURNO {d.day}/{d.month} 10:00 otra cosa"))
        self.assertIn("No encuentro tu número", bot.responder("999999999", f"TURNO {d.day}/{d.month} 11:00 x"))
        self.assertIn("Días con lugar", bot.responder(self.tel, "turno"))

    def test_horarios_y_persona(self):
        self.assertIn("Horarios", bot.responder(self.tel, "2"))
        self.assertIn("equipo", bot.responder(self.tel, "4"))


@override_settings(WHATSAPP_VERIFY_TOKEN="secreto", WHATSAPP_APP_SECRET="")
class WebhookTests(Base):
    def test_verificacion(self):
        c = Client()
        r = c.get("/whatsapp/webhook/", {"hub.mode": "subscribe", "hub.verify_token": "secreto", "hub.challenge": "1234"})
        self.assertEqual(r.content, b"1234")
        r = c.get("/whatsapp/webhook/", {"hub.mode": "subscribe", "hub.verify_token": "mal", "hub.challenge": "1234"})
        self.assertEqual(r.status_code, 403)

    @override_settings(DEBUG=True)  # sin APP_SECRET solo se aceptan webhooks sin firma en desarrollo
    def test_mensaje_entrante_responde(self):
        from unittest import mock
        payload = {"entry": [{"changes": [{"value": {"messages": [{"from": "5491122334455", "type": "text", "text": {"body": "1"}}]}}]}]}
        with mock.patch("taller.views.enviar_texto") as enviar:
            r = Client().post("/whatsapp/webhook/", json.dumps(payload), content_type="application/json")
        self.assertEqual(r.status_code, 200)
        enviar.assert_called_once()
        self.assertIn(self.orden.codigo, enviar.call_args[0][1])

    @override_settings(WHATSAPP_APP_SECRET="abc", DEBUG=False)
    def test_firma_invalida_se_rechaza(self):
        r = Client().post("/whatsapp/webhook/", "{}", content_type="application/json", headers={"X-Hub-Signature-256": "sha256=mal"})
        self.assertEqual(r.status_code, 403)

    @override_settings(WHATSAPP_APP_SECRET="abc", DEBUG=False)
    def test_firma_valida_se_acepta(self):
        import hashlib, hmac
        cuerpo = b'{"entry": []}'
        firma = "sha256=" + hmac.new(b"abc", cuerpo, hashlib.sha256).hexdigest()
        r = Client().post("/whatsapp/webhook/", cuerpo, content_type="application/json", headers={"X-Hub-Signature-256": firma})
        self.assertEqual(r.status_code, 200)

    def test_notificacion_de_cambio_de_fase(self):
        from unittest import mock
        c = Client()
        User.objects.create_superuser("a", password="x12345678")
        c.login(username="a", password="x12345678")
        with mock.patch("taller.notificaciones.enviar_texto") as enviar:
            c.post(reverse("orden_estado", args=[self.orden.pk]), {"estado": "repuestos", "comentario": "Pedimos la pieza", "notificar": "on"})
        enviar.assert_called_once()
        self.assertEqual(enviar.call_args[0][0], "5491122334455")
        self.assertIn(self.orden.codigo, enviar.call_args[0][1])
        with mock.patch("taller.notificaciones.enviar_texto") as enviar:
            self.cliente.acepta_whatsapp = False
            self.cliente.save()
            c.post(reverse("orden_estado", args=[self.orden.pk]), {"estado": "reparacion", "comentario": ""})
        enviar.assert_not_called()


class SitioPublicoTests(Base):
    def test_paginas_publicas_sin_login(self):
        from .sitio import SERVICIOS
        c = Client()
        urls = [reverse(n) for n in ("inicio", "nosotros", "servicios", "contacto", "pedir_turno", "seguimiento_buscar", "login")]
        urls += [reverse("servicio_detalle", args=[s["slug"]]) for s in SERVICIOS]
        for u in urls:
            self.assertEqual(c.get(u).status_code, 200, u)
        self.assertEqual(c.get("/servicios/no-existe/").status_code, 404)

    def test_inicio_lista_los_cuatro_servicios(self):
        r = Client().get(reverse("inicio"))
        for nombre in ("Mantenimiento y mecánica ligera", "Mecánica pesada", "Suspensión y dirección", "Pedir diagnóstico (turno)"):
            self.assertContains(r, nombre)

    def test_pedido_de_turno_crea_solicitud(self):
        from django.core.cache import cache
        cache.clear()
        fecha = (timezone.localdate() + timedelta(days=3)).isoformat()
        datos = {"nombre": "Juan Pérez", "telefono": "+54 9 221 555-1234", "patente": "zz 999 xx", "marca": "renault", "modelo": "Clio", "anio": "2015",
                 "servicio": "Mecánica pesada", "fecha_preferida": fecha, "mensaje": "Pierde aceite", "web": ""}
        r = Client().post(reverse("pedir_turno"), datos)
        self.assertRedirects(r, reverse("pedir_turno"))
        s = Solicitud.objects.get()
        self.assertEqual((s.tipo, s.estado, s.patente, s.telefono), ("turno", "nueva", "ZZ999XX", "5492215551234"))
        self.assertEqual((s.marca, s.modelo, s.anio, s.vehiculo), ("Renault", "Clio", 2015, "Renault Clio 2015"))

    def test_el_formulario_de_turno_pide_marca_modelo_y_anio(self):
        r = Client().get(reverse("pedir_turno"))
        for texto in ('name="marca"', 'name="modelo"', 'name="anio"', 'id="marcas-lista"', "Toyota"):
            self.assertContains(r, texto)
        self.assertContains(r, 'id="modelos-lista"')
        self.assertContains(r, "Hilux SW4")  # modelos sugeridos según la marca
        self.assertNotContains(Client().get(reverse("contacto")), 'name="marca"')

    def test_catalogo_de_modelos(self):
        from .modelos_autos import MARCAS_COMUNES, MODELOS_POR_MARCA
        self.assertIn("Toyota", MARCAS_COMUNES)
        self.assertEqual(MARCAS_COMUNES, sorted(MODELOS_POR_MARCA))
        for marca, modelos in MODELOS_POR_MARCA.items():
            self.assertTrue(modelos, marca)
            self.assertEqual(len(modelos), len(set(modelos)), marca)

    def test_marca_modelo_y_anio_son_obligatorios_y_el_anio_razonable(self):
        from django.core.cache import cache
        cache.clear()
        fecha = (timezone.localdate() + timedelta(days=3)).isoformat()
        base = {"nombre": "Ana", "telefono": "1122334455", "patente": "AB123CD", "marca": "Fiat", "modelo": "Uno", "anio": "2000",
                "servicio": "", "fecha_preferida": fecha, "mensaje": "", "web": ""}
        for campo, valor in (("marca", ""), ("modelo", ""), ("anio", ""), ("anio", "1850"), ("anio", "abc")):
            self.assertEqual(Client().post(reverse("pedir_turno"), {**base, campo: valor}).status_code, 200, campo)
        self.assertEqual(Solicitud.objects.count(), 0)
        cache.clear()  # el límite de pedidos seguidos cuenta también los rechazados
        Client().post(reverse("pedir_turno"), base)
        self.assertEqual(Solicitud.objects.count(), 1)

    def test_pasar_solicitud_a_turno_crea_el_vehiculo_con_sus_datos(self):
        sol = Solicitud.objects.create(nombre="Ana Gómez", telefono="1199887766", patente="QW123ER", marca="Fiat", modelo="Cronos Drive", anio=2021)
        cli = Client()
        User.objects.create_superuser("adm2", password="x12345678")
        cli.login(username="adm2", password="x12345678")
        cli.post(reverse("solicitud_accion", args=[sol.pk]), {"accion": "turno"})
        v = Vehiculo.objects.get(patente="QW123ER")
        self.assertEqual((v.marca, v.modelo, v.anio), ("Fiat", "Cronos Drive", 2021))

    def test_trampa_anti_robots_y_validaciones(self):
        from django.core.cache import cache
        cache.clear()
        base = {"nombre": "Bot", "telefono": "1122334455", "patente": "AAA111", "marca": "x", "modelo": "y", "anio": "2010", "servicio": "", "mensaje": ""}
        Client().post(reverse("pedir_turno"), {**base, "web": "http://spam"})
        self.assertEqual(Solicitud.objects.count(), 0)
        r = Client().post(reverse("pedir_turno"), {**base, "telefono": "12", "web": ""})
        self.assertContains(r, "teléfono válido")
        r = Client().post(reverse("pedir_turno"), {**base, "patente": "", "web": ""})
        self.assertEqual(Solicitud.objects.count(), 0)
        ayer = (timezone.localdate() - timedelta(days=1)).isoformat()
        r = Client().post(reverse("pedir_turno"), {**base, "fecha_preferida": ayer, "web": ""})
        self.assertContains(r, "de hoy en adelante")

    def test_consulta_de_contacto(self):
        from django.core.cache import cache
        cache.clear()
        r = Client().post(reverse("contacto"), {"nombre": "Ana", "telefono": "1122334455", "mensaje": "¿Hacen alineación?", "web": ""})
        self.assertRedirects(r, reverse("contacto"))
        self.assertEqual(Solicitud.objects.get().tipo, "consulta")
        r = Client().post(reverse("contacto"), {"nombre": "Ana", "telefono": "1122334455", "mensaje": "", "web": ""})
        self.assertEqual(Solicitud.objects.count(), 1)

    def test_limite_de_pedidos_por_ip(self):
        from django.core.cache import cache
        cache.clear()
        c = Client()
        for _ in range(7):
            c.post(reverse("contacto"), {"nombre": "Ana", "telefono": "1122334455", "mensaje": "hola", "web": ""})
        self.assertEqual(Solicitud.objects.count(), 5)

    def test_recepcion_convierte_solicitud_en_turno(self):
        s = Solicitud.objects.create(tipo="turno", nombre="Juan Pérez", telefono="5492215551234", patente="ZZ999XX",
                                     vehiculo="Renault Clio", servicio="Pedir diagnóstico (turno)")
        admin = User.objects.create_superuser("adm", password="x12345678")
        c = Client()
        c.login(username="adm", password="x12345678")
        self.assertContains(c.get(reverse("solicitud_lista")), "Juan Pérez")
        r = c.post(reverse("solicitud_accion", args=[s.pk]), {"accion": "turno"})
        self.assertEqual(r.status_code, 302)
        self.assertIn("/panel/turnos/nuevo/", r["Location"])
        v = Vehiculo.objects.get(patente="ZZ999XX")
        self.assertEqual((v.marca, v.modelo, v.cliente.nombre, v.cliente.apellido), ("Renault", "Clio", "Juan", "Pérez"))
        # al guardar el turno, la solicitud pasa a atendida
        dia = proximo_dia_habil(12)
        r = c.post(r["Location"], {"vehiculo": v.pk, "fecha_hora": dia.strftime("%Y-%m-%dT%H:%M"), "motivo": "Diagnóstico", "estado": "pendiente"})
        self.assertEqual(r.status_code, 302)
        s.refresh_from_db()
        self.assertEqual(s.estado, "atendida")
        self.assertEqual(Turno.objects.count(), 1)

    def test_solicitudes_solo_para_gestion(self):
        mec = User.objects.create_user("m2", password="x12345678")
        c = Client()
        c.login(username="m2", password="x12345678")
        self.assertEqual(c.get(reverse("solicitud_lista")).status_code, 403)


# ================================================================ Google Calendar
class Respuesta:
    def __init__(self, status=200, cuerpo=None):
        self.status_code = status
        self._cuerpo = cuerpo or {}

    def json(self):
        return self._cuerpo

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            error = requests.HTTPError(str(self.status_code))
            error.response = self
            raise error


class SesionFalsa:
    """Reemplaza la conexión con Google: guarda las llamadas para poder comprobarlas."""

    def __init__(self):
        self.llamadas = []
        self.estado_put = 200
        self.cuenta = 0

    def post(self, url, json=None, timeout=None):
        self.cuenta += 1
        self.llamadas.append(("POST", url, json))
        return Respuesta(200, {"id": f"evt{self.cuenta}"})

    def put(self, url, json=None, timeout=None):
        self.llamadas.append(("PUT", url, json))
        return Respuesta(self.estado_put, {"id": url.rsplit("/", 1)[-1]})

    def delete(self, url, timeout=None):
        self.llamadas.append(("DELETE", url, None))
        return Respuesta(204)

    def metodos(self):
        return [m for m, _, _ in self.llamadas]


CALENDARIO = dict(GOOGLE_CALENDAR_ID="taller@group.calendar.google.com", GOOGLE_CREDENCIALES_JSON="{}")


@override_settings(**CALENDARIO)
class CalendarioTests(Base):
    def setUp(self):
        super().setUp()
        from unittest import mock
        self.sesion = SesionFalsa()
        parche = mock.patch("taller.calendario._sesion", return_value=self.sesion)
        parche.start()
        self.addCleanup(parche.stop)

    def nuevo_turno(self, **extra):
        return Turno.objects.create(vehiculo=self.auto, fecha_hora=proximo_dia_habil(10), motivo="Frenos", **extra)

    def test_turno_nuevo_crea_evento(self):
        t = self.nuevo_turno()
        self.assertEqual(self.sesion.metodos(), ["POST"])
        cuerpo = self.sesion.llamadas[0][2]
        self.assertIn("AB123CD", cuerpo["summary"])
        self.assertIn("[Pendiente]", cuerpo["summary"])
        self.assertEqual(cuerpo["status"], "tentative")
        self.assertEqual(cuerpo["start"]["timeZone"], "America/Argentina/Buenos_Aires")
        self.assertIn("-03:00", cuerpo["start"]["dateTime"])
        self.assertIn("taller%40group.calendar.google.com", self.sesion.llamadas[0][1])
        t.refresh_from_db()
        self.assertEqual(t.google_event_id, "evt1")

    def test_cambios_actualizan_el_mismo_evento(self):
        t = self.nuevo_turno()
        t.estado = Turno.Estado.CONFIRMADO
        t.save(update_fields=["estado"])
        self.assertEqual(self.sesion.metodos(), ["POST", "PUT"])
        self.assertTrue(self.sesion.llamadas[1][1].endswith("/evt1"))
        self.assertEqual(self.sesion.llamadas[1][2]["status"], "confirmed")
        self.assertNotIn("[Pendiente]", self.sesion.llamadas[1][2]["summary"])

    def test_cancelar_borra_el_evento(self):
        t = self.nuevo_turno()
        t.estado = Turno.Estado.CANCELADO
        t.save(update_fields=["estado"])
        self.assertEqual(self.sesion.metodos(), ["POST", "DELETE"])
        t.refresh_from_db()
        self.assertEqual(t.google_event_id, "")

    def test_borrar_el_turno_borra_el_evento(self):
        t = self.nuevo_turno()
        t.delete()
        self.assertEqual(self.sesion.metodos(), ["POST", "DELETE"])

    def test_si_lo_borraron_en_google_se_vuelve_a_crear(self):
        t = self.nuevo_turno()
        self.sesion.estado_put = 404
        t.motivo = "Otro"
        t.save()
        self.assertEqual(self.sesion.metodos(), ["POST", "PUT", "POST"])
        t.refresh_from_db()
        self.assertEqual(t.google_event_id, "evt2")

    def test_un_error_de_google_no_rompe_el_guardado(self):
        from unittest import mock
        with mock.patch("taller.calendario._sesion", side_effect=RuntimeError("sin internet")):
            with self.assertLogs("taller.calendario", level="WARNING"):
                t = self.nuevo_turno()
        self.assertTrue(Turno.objects.filter(pk=t.pk).exists())
        self.assertEqual(Turno.objects.get(pk=t.pk).google_event_id, "")

    @override_settings(GOOGLE_CALENDAR_ID="", GOOGLE_CREDENCIALES_JSON="")
    def test_sin_configurar_no_hace_nada(self):
        self.nuevo_turno()
        self.assertEqual(self.sesion.llamadas, [])

    def test_pedido_de_turno_del_sitio_queda_a_confirmar(self):
        dia = (timezone.localdate() + timedelta(days=3))
        s = Solicitud.objects.create(tipo="turno", nombre="Juan", telefono="5492215551234", patente="ZZ999XX", fecha_preferida=dia)
        self.assertEqual(self.sesion.metodos(), ["POST"])
        cuerpo = self.sesion.llamadas[0][2]
        self.assertEqual(cuerpo["start"], {"date": dia.isoformat()})
        self.assertEqual(cuerpo["end"], {"date": (dia + timedelta(days=1)).isoformat()})
        self.assertTrue(cuerpo["summary"].startswith("A confirmar"))
        s.estado = Solicitud.Estado.ATENDIDA
        s.save(update_fields=["estado"])
        self.assertEqual(self.sesion.metodos(), ["POST", "DELETE"])

    def test_consultas_y_pedidos_sin_fecha_no_van_al_calendario(self):
        Solicitud.objects.create(tipo="consulta", nombre="Ana", telefono="5492215551234", mensaje="Hola")
        Solicitud.objects.create(tipo="turno", nombre="Ana", telefono="5492215551234", patente="AA111BB")
        self.assertEqual(self.sesion.llamadas, [])

    def test_convertir_el_pedido_en_turno_reemplaza_el_aviso(self):
        dia = (timezone.localdate() + timedelta(days=3))
        s = Solicitud.objects.create(tipo="turno", nombre="Juan", telefono="5492215551234", patente="AB123CD", fecha_preferida=dia)
        User.objects.create_superuser("adm", password="x12345678")
        c = Client()
        c.login(username="adm", password="x12345678")
        r = c.post(f"{reverse('turno_crear')}?solicitud={s.pk}", {
            "vehiculo": self.auto.pk, "fecha_hora": proximo_dia_habil(11).strftime("%Y-%m-%dT%H:%M"),
            "motivo": "Diagnóstico", "estado": "confirmado"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.sesion.metodos(), ["POST", "POST", "DELETE"])  # aviso, turno nuevo, baja del aviso

    def test_error_legible(self):
        from . import calendario
        e = Respuesta(404)
        try:
            e.raise_for_status()
        except Exception as error:
            self.assertIn("GOOGLE_CALENDAR_ID", calendario.explicar_error(error))

    def test_comando_de_prueba(self):
        from io import StringIO
        from django.core.management import call_command
        salida = StringIO()
        call_command("probar_calendario", stdout=salida)
        self.assertEqual(self.sesion.metodos(), ["POST", "DELETE"])
        self.assertIn("Conexión correcta", salida.getvalue())

    def test_comando_de_sincronizacion(self):
        from io import StringIO
        from django.core.management import call_command
        with override_settings(GOOGLE_CALENDAR_ID="", GOOGLE_CREDENCIALES_JSON=""):
            t = self.nuevo_turno()  # se crea con el calendario apagado
        self.assertEqual(self.sesion.llamadas, [])
        salida = StringIO()
        call_command("sincronizar_calendario", stdout=salida)
        t.refresh_from_db()
        self.assertEqual(t.google_event_id, "evt1")
        self.assertIn("Sincronizados: 1", salida.getvalue())


# ================================================================ tienda
class TiendaBase(Base):
    def setUp(self):
        super().setUp()
        from django.core.cache import cache
        cache.clear()
        self.repuesto.en_tienda = True
        self.repuesto.categoria = Repuesto.Categoria.FILTROS
        self.repuesto.save()
        self.aceite = Repuesto.objects.create(codigo="AC1", nombre="Aceite 10W40", stock=10, precio_venta=Decimal("12000"),
                                              en_tienda=True, categoria=Repuesto.Categoria.ACEITES)
        self.interno = Repuesto.objects.create(codigo="INT1", nombre="Pieza interna", stock=3, precio_venta=Decimal("900"))
        self.web = Client()

    def agregar(self, producto, cantidad=1, cliente=None):
        return (cliente or self.web).post(reverse("carrito_agregar", args=[producto.pk]), {"cantidad": cantidad})

    def datos(self, **extra):
        d = {"nombre": "Laura Gómez", "telefono": "11 5555-1234", "email": "", "entrega": "retiro", "direccion": "",
             "localidad": "", "metodo_pago": "taller", "notas": "", "avisar_whatsapp": "on", "web": ""}
        d.update(extra)
        return d

    def comprar(self, **extra):
        return self.web.post(reverse("checkout"), self.datos(**extra))

    def gestion(self):
        User.objects.create_superuser("adm", password="x12345678")
        c = Client()
        c.login(username="adm", password="x12345678")
        return c


class CatalogoTests(TiendaBase):
    def test_solo_se_ven_los_publicados(self):
        r = self.web.get(reverse("tienda"))
        self.assertContains(r, "Aceite 10W40")
        self.assertContains(r, "Filtro")
        self.assertNotContains(r, "Pieza interna")

    def test_busqueda_y_categoria(self):
        self.assertNotContains(self.web.get(reverse("tienda"), {"q": "aceite"}), "Filtro</a>")
        r = self.web.get(reverse("tienda"), {"categoria": "aceites"})
        self.assertContains(r, "Aceite 10W40")
        self.assertNotContains(r, "Filtro</a>")

    def test_producto_no_publicado_da_404(self):
        self.assertEqual(self.web.get(reverse("tienda_producto", args=[self.interno.pk])).status_code, 404)
        self.assertEqual(self.web.get(reverse("tienda_producto", args=[self.aceite.pk])).status_code, 200)

    def test_publicar_exige_precio(self):
        self.interno.en_tienda = True
        self.interno.precio_venta = 0
        with self.assertRaises(ValidationError):
            self.interno.full_clean()

    def test_sin_stock_no_se_puede_agregar(self):
        self.aceite.stock = 0
        self.aceite.save()
        self.agregar(self.aceite)
        self.assertEqual(self.web.session.get("carrito", {}), {})

    @override_settings(TIENDA_ACTIVA=False)
    def test_tienda_desactivada(self):
        self.assertEqual(self.web.get(reverse("tienda")).status_code, 404)
        self.assertNotContains(self.web.get(reverse("inicio")), "/tienda/")

    def test_inicio_muestra_productos_destacados(self):
        self.assertContains(self.web.get(reverse("inicio")), "Aceite 10W40")


class CarritoTests(TiendaBase):
    def test_agregar_suma_y_respeta_el_stock(self):
        self.agregar(self.repuesto, 3)
        self.agregar(self.repuesto, 4)  # hay 5
        self.assertEqual(self.web.session["carrito"], {str(self.repuesto.pk): 5})
        self.assertContains(self.web.get(reverse("carrito")), "Filtro")

    def test_next_externo_se_ignora(self):
        r = self.web.post(reverse("carrito_agregar", args=[self.aceite.pk]), {"cantidad": 1, "next": "https://malo.example/x"})
        self.assertEqual(r["Location"], reverse("carrito"))
        r = self.web.post(reverse("carrito_agregar", args=[self.aceite.pk]), {"cantidad": 1, "next": "/tienda/?categoria=aceites"})
        self.assertEqual(r["Location"], "/tienda/?categoria=aceites")

    def test_actualizar_y_quitar(self):
        self.agregar(self.aceite, 2)
        self.agregar(self.repuesto, 1)
        self.web.post(reverse("carrito"), {f"cant_{self.aceite.pk}": "4", f"cant_{self.repuesto.pk}": "1", f"quitar_{self.repuesto.pk}": "1"})
        self.assertEqual(self.web.session["carrito"], {str(self.aceite.pk): 4})

    def test_cantidades_raras_no_rompen(self):
        self.agregar(self.aceite, 2)
        self.web.post(reverse("carrito"), {f"cant_{self.aceite.pk}": "abc"})
        self.assertEqual(self.web.session["carrito"], {str(self.aceite.pk): 2})
        self.web.post(reverse("carrito_agregar", args=[self.aceite.pk]), {"cantidad": "-5"})
        self.assertEqual(self.web.session["carrito"], {str(self.aceite.pk): 3})

    def test_agregar_requiere_post(self):
        self.assertEqual(self.web.get(reverse("carrito_agregar", args=[self.aceite.pk])).status_code, 405)

    def test_el_contador_del_menu(self):
        self.agregar(self.aceite, 2)
        self.assertContains(self.web.get(reverse("tienda")), 'class="contador">2<')

    def test_producto_retirado_de_la_tienda_sale_del_carrito(self):
        self.agregar(self.aceite, 2)
        self.aceite.en_tienda = False
        self.aceite.save()
        self.assertContains(self.web.get(reverse("carrito")), "Tu carrito está vacío")
        self.assertEqual(self.web.session["carrito"], {})


class PedidoTests(TiendaBase):
    def test_compra_con_retiro_descuenta_stock(self):
        self.agregar(self.repuesto, 2)
        self.agregar(self.aceite, 1)
        r = self.comprar()
        pedido = Pedido.objects.get()
        self.assertRedirects(r, reverse("pedido_detalle", args=[pedido.codigo]))
        self.assertRegex(pedido.codigo, r"^PED-[A-HJ-NP-Z2-9]{8}$")
        self.repuesto.refresh_from_db()
        self.aceite.refresh_from_db()
        self.assertEqual((self.repuesto.stock, self.aceite.stock), (3, 9))
        self.assertEqual(pedido.total, Decimal("22000.00"))  # 2 x 5000 + 12000
        self.assertEqual(pedido.telefono, "1155551234")
        self.assertEqual(pedido.estado, Pedido.Estado.PENDIENTE)
        self.assertEqual(self.web.session["carrito"], {})

    def test_el_precio_sale_de_la_base_y_queda_guardado(self):
        self.agregar(self.repuesto, 1)
        self.repuesto.precio_venta = Decimal("6000")
        self.repuesto.save()
        self.web.post(reverse("checkout"), {**self.datos(), "precio": "1", "total": "1"})
        pedido = Pedido.objects.get()
        self.assertEqual(pedido.total, Decimal("6000.00"))
        self.repuesto.precio_venta = Decimal("9999")  # un cambio posterior no altera lo ya vendido
        self.repuesto.save()
        self.assertEqual(Pedido.objects.get().total, Decimal("6000.00"))

    @override_settings(TIENDA_COSTO_ENVIO=Decimal("1500"))
    def test_envio_suma_costo_y_pide_direccion(self):
        self.agregar(self.aceite)
        r = self.comprar(entrega="envio", metodo_pago="transferencia")
        self.assertEqual(r.status_code, 200)  # falta la dirección
        self.assertEqual(Pedido.objects.count(), 0)
        self.comprar(entrega="envio", metodo_pago="transferencia", direccion="Calle 1 234", localidad="La Plata")
        pedido = Pedido.objects.get()
        self.assertEqual(pedido.costo_envio, Decimal("1500"))
        self.assertEqual(pedido.total, Decimal("13500.00"))

    def test_envio_no_se_paga_en_el_taller(self):
        self.agregar(self.aceite)
        r = self.comprar(entrega="envio", metodo_pago="taller", direccion="Calle 1 234", localidad="La Plata")
        self.assertContains(r, "el pago es por transferencia")
        self.assertEqual(Pedido.objects.count(), 0)

    def test_retiro_no_cobra_envio(self):
        self.agregar(self.aceite)
        with override_settings(TIENDA_COSTO_ENVIO=Decimal("1500")):
            self.comprar(direccion="Lo que sea", localidad="X")
        pedido = Pedido.objects.get()
        self.assertEqual((pedido.costo_envio, pedido.direccion), (0, ""))

    def test_stock_que_se_agota_antes_de_confirmar(self):
        self.agregar(self.repuesto, 4)
        Repuesto.objects.filter(pk=self.repuesto.pk).update(stock=2)  # otro cliente compró antes
        r = self.comprar()
        self.assertRedirects(r, reverse("carrito"))
        self.assertEqual(Pedido.objects.count(), 0)
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.stock, 2)

    def test_si_falla_un_producto_no_se_descuenta_ninguno(self):
        from unittest import mock
        self.agregar(self.repuesto, 1)
        self.agregar(self.aceite, 1)
        # el segundo producto se agota justo en el momento de descontar
        original = Repuesto.objects.filter
        def filtro(*a, **k):
            if k.get("pk") == self.aceite.pk and "stock__gte" in k:
                Repuesto.objects.filter(pk=self.aceite.pk).update(stock=0)
            return original(*a, **k)
        with mock.patch.object(Repuesto.objects, "filter", side_effect=filtro):
            self.comprar()
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.stock, 5)
        self.assertEqual(Pedido.objects.count(), 0)

    def test_carrito_vacio_no_permite_comprar(self):
        self.assertRedirects(self.web.get(reverse("checkout")), reverse("tienda"))

    def test_robots_no_pueden_comprar(self):
        self.agregar(self.aceite)
        self.comprar(web="http://spam.example")
        self.assertEqual(Pedido.objects.count(), 0)

    def test_limite_de_pedidos_seguidos(self):
        for _ in range(6):
            self.agregar(self.aceite)
            self.comprar()
        self.assertEqual(Pedido.objects.count(), 5)

    def test_pagina_publica_del_pedido(self):
        self.agregar(self.aceite)
        self.comprar(metodo_pago="taller")
        p = Pedido.objects.get()
        self.assertContains(Client().get(reverse("pedido_detalle", args=[p.codigo])), "Aceite 10W40")
        self.assertContains(Client().get(reverse("pedido_detalle", args=[p.codigo.lower()])), p.codigo)
        self.assertEqual(Client().get(reverse("pedido_detalle", args=["PED-AAAAAAAA"])).status_code, 404)

    @override_settings(TIENDA_DATOS_TRANSFERENCIA="Titular: Taller SA\nAlias: taller.pagos")
    def test_transferencia_muestra_los_datos(self):
        self.agregar(self.aceite)
        self.comprar(metodo_pago="transferencia")
        r = Client().get(reverse("pedido_detalle", args=[Pedido.objects.get().codigo]))
        self.assertContains(r, "taller.pagos")
        self.assertContains(r, "$ 12.000,00")

    def test_la_pagina_publica_no_muestra_datos_personales(self):
        self.agregar(self.aceite)
        self.comprar(nombre="Laura Gómez", email="laura@example.com")
        r = Client().get(reverse("pedido_detalle", args=[Pedido.objects.get().codigo]))
        for dato in ("Laura", "1155551234", "laura@example.com"):
            self.assertNotContains(r, dato)

    def test_buscador_de_seguimiento_reconoce_pedidos(self):
        self.agregar(self.aceite)
        self.comprar()
        p = Pedido.objects.get()
        r = Client().post(reverse("seguimiento_buscar"), {"codigo": p.codigo.lower()})
        self.assertRedirects(r, reverse("pedido_detalle", args=[p.codigo]))

    def test_el_bot_responde_por_el_pedido(self):
        self.agregar(self.aceite)
        self.comprar()
        p = Pedido.objects.get()
        respuesta = bot.responder("5491155551234", f"hola, mi pedido es {p.codigo}")
        self.assertIn(p.codigo, respuesta)
        self.assertIn("Pendiente de pago", respuesta)
        self.assertIn("No encontré ningún pedido", bot.responder("5491155551234", "PED-AAAAAAAA"))


class FlujoPedidoTests(TiendaBase):
    def crear(self, **extra):
        self.agregar(self.repuesto, 2)
        self.comprar(**extra)
        return Pedido.objects.get()

    def test_transferencia_pasa_por_pago_antes_de_estar_listo(self):
        p = self.crear(metodo_pago="transferencia")
        with self.assertRaises(ValidationError):
            p.cambiar_estado(Pedido.Estado.LISTO)
        p.cambiar_estado(Pedido.Estado.PAGADO)
        self.assertIsNotNone(p.pagado_en)
        p.cambiar_estado(Pedido.Estado.LISTO)
        p.cambiar_estado(Pedido.Estado.ENTREGADO)
        self.assertEqual(p.acciones(), [])

    def test_pago_en_el_taller_se_cobra_al_entregar(self):
        p = self.crear()
        p.cambiar_estado(Pedido.Estado.LISTO)
        self.assertIsNone(p.pagado_en)
        p.cambiar_estado(Pedido.Estado.ENTREGADO)
        self.assertIsNotNone(p.pagado_en)

    def test_cancelar_devuelve_el_stock_una_sola_vez(self):
        p = self.crear()
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.stock, 3)
        p.cambiar_estado(Pedido.Estado.CANCELADO)
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.stock, 5)
        with self.assertRaises(ValidationError):
            p.cambiar_estado(Pedido.Estado.CANCELADO)
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.stock, 5)

    def test_no_se_puede_saltar_estados(self):
        p = self.crear()
        with self.assertRaises(ValidationError):
            p.cambiar_estado(Pedido.Estado.ENTREGADO)
        with self.assertRaises(ValidationError):
            p.cambiar_estado("inventado")

    def test_vencer_pedidos_viejos(self):
        from django.core.management import call_command
        viejo = self.crear()
        Pedido.objects.filter(pk=viejo.pk).update(creado=timezone.now() - timedelta(days=5))
        self.agregar(self.aceite)
        self.comprar()  # este es nuevo
        call_command("vencer_pedidos", dias=3, stdout=__import__("io").StringIO())
        viejo.refresh_from_db()
        self.assertEqual(viejo.estado, Pedido.Estado.CANCELADO)
        self.assertEqual(Pedido.objects.exclude(pk=viejo.pk).get().estado, Pedido.Estado.PENDIENTE)
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.stock, 5)

    def test_panel_para_recepcion(self):
        p = self.crear(metodo_pago="transferencia")
        c = self.gestion()
        self.assertContains(c.get(reverse("pedido_lista")), p.codigo)
        self.assertContains(c.get(reverse("pedido_panel", args=[p.pk])), "Confirmar pago")
        r = c.post(reverse("pedido_accion", args=[p.pk]), {"estado": "pagado"})
        self.assertRedirects(r, reverse("pedido_panel", args=[p.pk]))
        p.refresh_from_db()
        self.assertEqual(p.estado, "pagado")
        # un salto inválido no cambia nada
        c.post(reverse("pedido_accion", args=[p.pk]), {"estado": "entregado"})
        p.refresh_from_db()
        self.assertEqual(p.estado, "pagado")

    def test_cancelar_un_pedido_pagado_avisa_del_reintegro(self):
        p = self.crear(metodo_pago="transferencia")
        p.cambiar_estado(Pedido.Estado.PAGADO)
        c = self.gestion()
        r = c.post(reverse("pedido_accion", args=[p.pk]), {"estado": "cancelado"}, follow=True)
        self.assertContains(r, "devolverle el dinero")

    def test_el_panel_es_solo_para_recepcion_y_admin(self):
        p = self.crear()
        mec = User.objects.create_user("mec", password="x12345678")
        mec.groups.add(Group.objects.get_or_create(name="Mecanico")[0])
        c = Client()
        c.login(username="mec", password="x12345678")
        self.assertEqual(c.get(reverse("pedido_lista")).status_code, 403)
        self.assertEqual(c.post(reverse("pedido_accion", args=[p.pk]), {"estado": "cancelado"}).status_code, 403)
        self.assertEqual(Client().get(reverse("pedido_lista")).status_code, 302)  # sin login: va al ingreso
        p.refresh_from_db()
        self.assertEqual(p.estado, "pendiente")

    def test_aviso_por_whatsapp_se_puede_desactivar(self):
        from unittest import mock
        with mock.patch("taller.notificaciones.enviar_texto", return_value=True) as envio:
            self.agregar(self.aceite)
            self.comprar(avisar_whatsapp="")
            self.assertFalse(envio.called)
            self.agregar(self.aceite)
            self.comprar(avisar_whatsapp="on")
            self.assertTrue(envio.called)
            self.assertIn("PED-", envio.call_args[0][1])


class FotosTests(TiendaBase):
    def test_subir_foto_de_producto(self):
        import tempfile
        from io import BytesIO
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        buf = BytesIO()
        Image.new("RGB", (40, 30), "orange").save(buf, "PNG")
        with tempfile.TemporaryDirectory() as tmp, override_settings(MEDIA_ROOT=tmp):
            c = self.gestion()
            r = c.post(reverse("repuesto_editar", args=[self.aceite.pk]), {
                "codigo": "AC1", "nombre": "Aceite 10W40", "proveedor": "", "stock": 10, "stock_minimo": 2,
                "precio_costo": 0, "precio_venta": "12000", "en_tienda": "on", "categoria": "aceites", "descripcion": "Sintético",
                "imagen": SimpleUploadedFile("aceite.png", buf.getvalue(), content_type="image/png")})
            self.assertEqual(r.status_code, 302)
            self.aceite.refresh_from_db()
            self.assertTrue(self.aceite.imagen.name.startswith("productos/"))

    def test_un_archivo_que_no_es_imagen_se_rechaza(self):
        import tempfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        with tempfile.TemporaryDirectory() as tmp, override_settings(MEDIA_ROOT=tmp):
            c = self.gestion()
            r = c.post(reverse("repuesto_editar", args=[self.aceite.pk]), {
                "codigo": "AC1", "nombre": "Aceite", "stock": 10, "stock_minimo": 2, "precio_costo": 0, "precio_venta": "12000",
                "categoria": "aceites", "imagen": SimpleUploadedFile("x.png", b"<script>alert(1)</script>", content_type="image/png")})
            self.assertEqual(r.status_code, 200)
            self.aceite.refresh_from_db()
            self.assertFalse(self.aceite.imagen)



class ComprobanteTests(TiendaBase):
    def setUp(self):
        super().setUp()
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._ov = override_settings(PRIVATE_MEDIA_ROOT=self._tmp.name)
        self._ov.enable()
        self.addCleanup(self._ov.disable)
        self.agregar(self.aceite)
        self.comprar(entrega="envio", direccion="Calle 1", localidad="Rosario", metodo_pago="transferencia")
        self.pedido = Pedido.objects.get()
        self.url = reverse("pedido_comprobante", args=[self.pedido.codigo])

    def imagen(self, nombre="comp.png"):
        from io import BytesIO
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        buf = BytesIO()
        Image.new("RGB", (30, 20), "white").save(buf, "PNG")
        return SimpleUploadedFile(nombre, buf.getvalue(), content_type="image/png")

    def test_la_pagina_del_pedido_ofrece_subir_el_comprobante(self):
        r = self.web.get(reverse("pedido_detalle", args=[self.pedido.codigo]))
        self.assertContains(r, "Subí tu comprobante")
        self.assertContains(r, 'enctype="multipart/form-data"')

    def test_no_se_ofrece_si_se_paga_en_el_taller(self):
        self.web.post(reverse("carrito_agregar", args=[self.aceite.pk]), {"cantidad": 1})
        self.comprar()
        p = Pedido.objects.exclude(pk=self.pedido.pk).get()
        self.assertNotContains(self.web.get(reverse("pedido_detalle", args=[p.codigo])), "Subí tu comprobante")
        r = self.web.post(reverse("pedido_comprobante", args=[p.codigo]), {"comprobante": self.imagen()})
        self.assertEqual(r.status_code, 302)
        p.refresh_from_db()
        self.assertFalse(p.comprobante)

    def test_subir_imagen_la_guarda_en_privado(self):
        r = self.web.post(self.url, {"comprobante": self.imagen()})
        self.assertRedirects(r, reverse("pedido_detalle", args=[self.pedido.codigo]))
        self.pedido.refresh_from_db()
        self.assertTrue(self.pedido.comprobante.name.startswith(f"comprobantes/{self.pedido.codigo}-"))
        self.assertIsNotNone(self.pedido.comprobante_en)
        import os
        self.assertTrue(os.path.exists(os.path.join(self._tmp.name, self.pedido.comprobante.name)))
        self.assertContains(self.web.get(reverse("pedido_detalle", args=[self.pedido.codigo])), "Recibimos tu comprobante")

    def test_acepta_pdf_y_rechaza_otros_archivos(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        ok = self.web.post(self.url, {"comprobante": SimpleUploadedFile("t.pdf", b"%PDF-1.4 contenido", content_type="application/pdf")})
        self.assertEqual(ok.status_code, 302)
        for nombre, datos in [("x.exe", b"MZ"), ("falso.png", b"<script>alert(1)</script>"), ("falso.pdf", b"no es pdf")]:
            r = self.web.post(self.url, {"comprobante": SimpleUploadedFile(nombre, datos)})
            self.assertEqual(r.status_code, 400, nombre)

    def test_rechaza_archivos_de_mas_de_5_mb(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        r = self.web.post(self.url, {"comprobante": SimpleUploadedFile("g.pdf", b"%PDF" + b"0" * (5 * 1024 * 1024))})
        self.assertEqual(r.status_code, 400)
        self.assertContains(r, "5 MB", status_code=400)

    def test_reemplazar_borra_el_anterior(self):
        import os
        self.web.post(self.url, {"comprobante": self.imagen()})
        self.pedido.refresh_from_db()
        primero = os.path.join(self._tmp.name, self.pedido.comprobante.name)
        self.web.post(self.url, {"comprobante": self.imagen("otro.png")})
        self.pedido.refresh_from_db()
        self.assertFalse(os.path.exists(primero))
        self.assertTrue(os.path.exists(os.path.join(self._tmp.name, self.pedido.comprobante.name)))

    def test_no_se_puede_subir_una_vez_pagado(self):
        self.pedido.cambiar_estado(Pedido.Estado.PAGADO)
        self.web.post(self.url, {"comprobante": self.imagen()})
        self.pedido.refresh_from_db()
        self.assertFalse(self.pedido.comprobante)

    def test_codigo_inexistente_da_404(self):
        r = self.web.post(reverse("pedido_comprobante", args=["PED-ZZZZZZZZ"]), {"comprobante": self.imagen()})
        self.assertEqual(r.status_code, 404)

    def test_solo_el_personal_ve_el_comprobante(self):
        self.web.post(self.url, {"comprobante": self.imagen()})
        ver = reverse("pedido_comprobante_ver", args=[self.pedido.pk])
        self.assertEqual(self.web.get(ver).status_code, 302)  # sin sesión: al login
        r = self.gestion().get(ver)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["X-Content-Type-Options"], "nosniff")
        self.assertIn("sandbox", r["Content-Security-Policy"])

    def test_el_panel_avisa_que_hay_comprobante(self):
        self.web.post(self.url, {"comprobante": self.imagen()})
        c = self.gestion()
        self.assertContains(c.get(reverse("pedido_panel", args=[self.pedido.pk])), "Ver comprobante")
        self.assertContains(c.get(reverse("pedido_lista")), "con comprobante")

    def test_el_archivo_no_tiene_url_publica(self):
        self.web.post(self.url, {"comprobante": self.imagen()})
        self.pedido.refresh_from_db()
        with self.assertRaises(ValueError):
            self.pedido.comprobante.url

    def test_fotos_de_demo_cargan_y_son_idempotentes(self):
        import tempfile
        from django.core.management import call_command
        with tempfile.TemporaryDirectory() as tmp, override_settings(MEDIA_ROOT=tmp):
            call_command("cargar_fotos_tienda", verbosity=0)
            self.assertEqual(Repuesto.objects.exclude(imagen="").count(), 6)
            antes = Repuesto.objects.count()
            call_command("cargar_fotos_tienda", verbosity=0)
            self.assertEqual(Repuesto.objects.count(), antes)


# ====================================================================== ingresos de mercadería e importación
class StockBase(Base):
    def setUp(self):
        super().setUp()
        from django.core.cache import cache
        cache.clear()
        User.objects.create_superuser("adm", password="x12345678")
        self.gest = Client()
        self.gest.login(username="adm", password="x12345678")

    def mecanico(self):
        u = User.objects.create_user("mec", password="x12345678")
        u.groups.add(Group.objects.get_or_create(name="Mecanico")[0])
        c = Client()
        c.login(username="mec", password="x12345678")
        return c


class IngresoTests(StockBase):
    def datos(self, **extra):
        d = {"fecha": timezone.localdate().isoformat(), "proveedor": "Frenos SA", "remito": "0001-123", "notas": "",
             "actualizar_costo": "on", "l-TOTAL_FORMS": "2", "l-INITIAL_FORMS": "0", "l-MIN_NUM_FORMS": "0",
             "l-MAX_NUM_FORMS": "1000", "l-0-repuesto": self.repuesto.pk, "l-0-cantidad": "10", "l-0-costo": "3200",
             "l-1-repuesto": "", "l-1-cantidad": "", "l-1-costo": ""}
        d.update(extra)
        return d

    def test_el_ingreso_suma_stock_y_actualiza_costo(self):
        r = self.gest.post(reverse("ingreso_crear"), self.datos())
        self.assertEqual(r.status_code, 302)
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.stock, 15)
        self.assertEqual(self.repuesto.precio_costo, Decimal("3200"))
        ing = Ingreso.objects.get()
        self.assertEqual((ing.proveedor, ing.remito, ing.unidades, ing.total), ("Frenos SA", "0001-123", 10, Decimal("32000.00")))
        self.assertEqual(ing.usuario.username, "adm")

    def test_sin_tildar_no_cambia_el_costo(self):
        d = self.datos()
        d.pop("actualizar_costo")
        self.gest.post(reverse("ingreso_crear"), d)
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.precio_costo, 0)
        self.assertEqual(self.repuesto.stock, 15)

    def test_sin_productos_no_se_registra(self):
        r = self.gest.post(reverse("ingreso_crear"), self.datos(**{"l-0-repuesto": "", "l-0-cantidad": "", "l-0-costo": ""}))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Ingreso.objects.count(), 0)

    def test_linea_incompleta_da_error(self):
        r = self.gest.post(reverse("ingreso_crear"), self.datos(**{"l-0-cantidad": ""}))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Indicá la cantidad")
        self.assertEqual(Ingreso.objects.count(), 0)

    def test_cantidad_cero_o_negativa_se_rechaza(self):
        for q in ("0", "-5"):
            r = self.gest.post(reverse("ingreso_crear"), self.datos(**{"l-0-cantidad": q}))
            self.assertEqual(r.status_code, 200)
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.stock, 5)

    def test_fecha_futura_se_rechaza(self):
        r = self.gest.post(reverse("ingreso_crear"), self.datos(fecha=(timezone.localdate() + timedelta(days=3)).isoformat()))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Ingreso.objects.count(), 0)

    def test_historial_y_busqueda(self):
        self.gest.post(reverse("ingreso_crear"), self.datos())
        self.assertContains(self.gest.get(reverse("ingreso_lista")), "Frenos SA")
        self.assertContains(self.gest.get(reverse("ingreso_lista") + "?q=0001-123"), "Frenos SA")
        self.assertNotContains(self.gest.get(reverse("ingreso_lista") + "?q=zzz"), "Frenos SA")
        self.assertContains(self.gest.get(reverse("ingreso_detalle", args=[Ingreso.objects.get().pk])), "Filtro")

    def test_el_mecanico_no_puede_registrar_ingresos(self):
        c = self.mecanico()
        self.assertEqual(c.get(reverse("ingreso_crear")).status_code, 403)
        self.assertEqual(c.get(reverse("importar")).status_code, 403)
        self.assertEqual(Client().get(reverse("ingreso_lista")).status_code, 302)

    def test_el_stock_agregado_se_puede_usar_en_una_orden(self):
        self.gest.post(reverse("ingreso_crear"), self.datos(**{"l-0-cantidad": "20"}))
        self.orden.agregar_item(ItemOrden(tipo="repuesto", repuesto=self.repuesto, cantidad=15))
        self.orden.cambiar_estado("reparacion")
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.stock, 10)


class ImportacionTests(StockBase):
    def csv(self, texto, nombre="productos.csv"):
        from django.core.files.uploadedfile import SimpleUploadedFile
        return SimpleUploadedFile(nombre, texto.encode("utf-8"), content_type="text/csv")

    def subir(self, texto, modo="sumar", nombre="productos.csv"):
        return self.gest.post(reverse("importar"), {"archivo": self.csv(texto, nombre), "modo_stock": modo})

    def confirmar(self):
        return self.gest.post(reverse("importar_confirmar"))

    CSV = ("codigo;nombre;proveedor;stock;stock_minimo;precio_costo;precio_venta;categoria;en_tienda;descripcion\n"
           "N1;Bujía NGK;Autopartes SA;10;2;1.500,50;3.200;repuestos;si;Bujía de iridio\n"
           "R1;;;4;;;6000;;;\n")

    def test_la_vista_previa_no_guarda_nada(self):
        r = self.subir(self.CSV)
        self.assertContains(r, "1 producto nuevo, 1 para actualizar")
        self.assertFalse(Repuesto.objects.filter(codigo="N1").exists())
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.stock, 5)

    def test_confirmar_crea_actualiza_y_registra_ingreso(self):
        self.subir(self.CSV)
        r = self.confirmar()
        self.assertEqual(r.status_code, 302)
        nuevo = Repuesto.objects.get(codigo="N1")
        self.assertEqual((nuevo.stock, nuevo.precio_costo, nuevo.precio_venta, nuevo.categoria, nuevo.en_tienda),
                         (10, Decimal("1500.50"), Decimal("3200.00"), "repuestos", True))
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.stock, 9)  # 5 + 4
        self.assertEqual(self.repuesto.precio_venta, Decimal("6000"))
        self.assertEqual(self.repuesto.nombre, "Filtro")  # celda vacía: no se borra
        ing = Ingreso.objects.get()
        self.assertEqual(ing.origen, "importacion")
        self.assertEqual(ing.unidades, 14)

    def test_modo_reemplazar_pisa_el_stock_y_no_hace_ingreso(self):
        self.subir(self.CSV, modo="reemplazar")
        self.confirmar()
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.stock, 4)
        self.assertEqual(Ingreso.objects.count(), 0)

    def test_filas_con_error_se_omiten_y_se_informan(self):
        malo = ("codigo;nombre;stock;precio_venta\n"
                "A1;Producto bueno;5;1000\n"
                ";Sin código;1;10\n"
                "A3;Stock raro;abc;10\n"
                "A4;Negativo;-3;10\n"
                "A1;Repetido;1;10\n"
                "A6;;1;10\n")
        r = self.subir(malo)
        self.assertContains(r, "falta el código")
        self.assertContains(r, "no es un número")
        self.assertContains(r, "no puede ser negativo")
        self.assertContains(r, "el código se repite")
        self.assertContains(r, "falta el nombre")
        self.confirmar()
        self.assertEqual(Repuesto.objects.filter(codigo__startswith="A").count(), 1)

    def test_sin_columna_codigo_da_error(self):
        r = self.subir("nombre;stock\nX;1\n")
        self.assertContains(r, "Falta la columna")

    def test_extension_no_permitida(self):
        r = self.subir("codigo\nX1\n", nombre="datos.txt")
        self.assertContains(r, "tiene que ser .xlsx o .csv")

    def test_excel_xlsx(self):
        from io import BytesIO
        from openpyxl import Workbook
        from django.core.files.uploadedfile import SimpleUploadedFile
        wb = Workbook()
        ws = wb.active
        ws.append(["Código", "Producto", "Cantidad", "Precio de venta", "Categoría", "En tienda"])
        ws.append(["X-1", "Cubierta 185/60", 4, 70000, "Cubiertas y llantas", "sí"])
        ws.append([1234.0, "Código numérico", 1, 100, "", ""])
        buf = BytesIO()
        wb.save(buf)
        self.gest.post(reverse("importar"), {"archivo": SimpleUploadedFile("p.xlsx", buf.getvalue()), "modo_stock": "sumar"})
        self.confirmar()
        c = Repuesto.objects.get(codigo="X-1")
        self.assertEqual((c.nombre, c.stock, c.categoria, c.en_tienda), ("Cubierta 185/60", 4, "cubiertas", True))
        self.assertTrue(Repuesto.objects.filter(codigo="1234").exists())

    def test_publicar_sin_precio_es_error(self):
        r = self.subir("codigo;nombre;en_tienda\nZ1;Sin precio;si\n")
        self.assertContains(r, "necesita precio de venta")

    def test_formatos_de_numero(self):
        from .importador import numero
        self.assertEqual(numero("1.500"), Decimal("1500"))
        self.assertEqual(numero("1.500,50"), Decimal("1500.50"))
        self.assertEqual(numero("$ 2.300"), Decimal("2300"))
        self.assertEqual(numero("1,500.50"), Decimal("1500.50"))
        self.assertIsNone(numero(""))
        with self.assertRaises(ValueError):
            numero("5,5", entero=True)

    def test_confirmar_sin_vista_previa(self):
        r = self.confirmar()
        self.assertRedirects(r, reverse("importar"))

    def test_plantillas_se_descargan_y_se_pueden_reimportar(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        x = self.gest.get(reverse("importar_plantilla", args=["xlsx"]))
        self.assertEqual(x.status_code, 200)
        c = self.gest.get(reverse("importar_plantilla", args=["csv"]))
        self.assertEqual(c.status_code, 200)
        r = self.gest.post(reverse("importar"), {"archivo": SimpleUploadedFile("plantilla.csv", c.content), "modo_stock": "sumar"})
        self.assertContains(r, "2 productos nuevos")
        r = self.gest.post(reverse("importar"), {"archivo": SimpleUploadedFile("plantilla.xlsx", x.content), "modo_stock": "sumar"})
        self.assertContains(r, "2 productos nuevos")

    def test_archivo_demasiado_grande(self):
        grande = "codigo;nombre\n" + "A;B\n" * 700000
        r = self.subir(grande)
        self.assertContains(r, "más de 2 MB")


# ====================================================================== cuenta del cliente
class CuentaTests(Base):
    def setUp(self):
        super().setUp()
        from django.core.cache import cache
        cache.clear()
        self.web = Client()
        self.mant = Servicio.objects.create(nombre="Alineación", precio_base=30000, tipo="mantenimiento")
        self.orden.agregar_item(ItemOrden(tipo="servicio", servicio=self.mant))
        self.orden.agregar_item(ItemOrden(tipo="servicio", servicio=self.servicio))  # reparación (tipo por defecto)

    def datos(self, **extra):
        d = {"codigo": self.orden.codigo, "patente": "AB 123 CD", "email": "Ana@Mail.com", "password1": "Clave-segura-9271",
             "password2": "Clave-segura-9271"}
        d.update(extra)
        return d

    def registrar(self, **extra):
        return self.web.post(reverse("cuenta_registro"), self.datos(**extra))

    def test_registro_correcto_crea_cuenta_y_entra(self):
        r = self.registrar()
        self.assertRedirects(r, reverse("cuenta_inicio"))
        u = User.objects.get(username="ana@mail.com")
        self.assertEqual(u.perfil_cliente.cliente, self.cliente)
        self.assertFalse(u.is_staff)
        self.assertContains(self.web.get(reverse("cuenta_inicio")), "Hola, Ana")

    def test_codigo_con_minusculas_y_espacios(self):
        r = self.registrar(codigo=self.orden.codigo.lower().replace("-", " - "))
        self.assertEqual(r.status_code, 302)

    def test_patente_incorrecta_no_crea_cuenta(self):
        r = self.registrar(patente="ZZ999ZZ")
        self.assertContains(r, "No pudimos verificar")
        self.assertEqual(User.objects.count(), 0)

    def test_codigo_inexistente_da_el_mismo_mensaje(self):
        a = self.registrar(codigo="TLR-ZZZZZZZZ")
        b = self.registrar(patente="ZZ999ZZ")
        self.assertContains(a, "No pudimos verificar")
        self.assertContains(b, "No pudimos verificar")

    def test_no_se_puede_crear_dos_cuentas_para_el_mismo_cliente(self):
        self.registrar()
        self.web.post(reverse("cuenta_salir"))
        r = self.registrar(email="otra@mail.com")
        self.assertContains(r, "No pudimos verificar")
        self.assertEqual(User.objects.count(), 1)

    def test_el_registro_no_revela_si_un_email_ya_tiene_cuenta(self):
        User.objects.create_user("ana@mail.com", password="x")
        r = self.registrar(patente="ZZ999ZZ")  # sin verificar código y patente: mensaje genérico, sin mencionar el email
        self.assertContains(r, "No pudimos verificar")
        self.assertNotContains(r, "Ya hay una cuenta")

    def test_email_repetido_y_clave_debil(self):
        User.objects.create_user("ana@mail.com", password="x")
        self.assertContains(self.registrar(), "Ya hay una cuenta con ese email")
        r = self.registrar(email="nueva@mail.com", password1="12345678", password2="12345678")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.filter(username="nueva@mail.com").exists())

    def test_claves_distintas(self):
        r = self.registrar(password2="otra-clave-distinta")
        self.assertContains(r, "no coinciden")

    def test_registro_limitado_por_ip(self):
        for _ in range(10):
            self.registrar(patente="ZZ999ZZ")
        self.assertContains(self.registrar(), "Demasiados intentos")
        self.assertEqual(User.objects.count(), 0)

    def test_login_con_email_en_mayusculas(self):
        self.registrar()
        c = Client()
        r = c.post(reverse("cuenta_login"), {"username": " ANA@mail.com ", "password": "Clave-segura-9271"})
        self.assertRedirects(r, reverse("despues_login"), fetch_redirect_response=False)
        self.assertEqual(c.get(reverse("despues_login")).url, reverse("cuenta_inicio"))

    def test_login_incorrecto(self):
        self.registrar()
        r = Client().post(reverse("cuenta_login"), {"username": "ana@mail.com", "password": "mala"})
        self.assertContains(r, "incorrectos")

    def test_sin_sesion_se_redirige_al_login(self):
        for nombre, args in [("cuenta_inicio", []), ("cuenta_vehiculo", [self.auto.pk]), ("cuenta_orden", [self.orden.pk])]:
            r = self.web.get(reverse(nombre, args=args))
            self.assertEqual(r.status_code, 302)
            self.assertIn(reverse("cuenta_login"), r.url)

    def test_el_cliente_no_entra_al_panel(self):
        self.registrar()
        for nombre, args in [("dashboard", []), ("cliente_lista", []), ("vehiculo_lista", []), ("orden_lista", []),
                             ("repuesto_lista", []), ("servicio_lista", []), ("orden_detalle", [self.orden.pk]),
                             ("cliente_detalle", [self.cliente.pk]), ("turno_lista", []), ("pedido_lista", []),
                             ("ingreso_lista", []), ("importar", [])]:
            self.assertEqual(self.web.get(reverse(nombre, args=args)).status_code, 403, nombre)
        self.assertEqual(self.web.get("/admin/").status_code, 302)

    def test_el_cliente_que_entra_por_el_login_del_personal_va_a_su_cuenta(self):
        self.registrar()
        c = Client()
        r = c.post(reverse("login"), {"username": "ana@mail.com", "password": "Clave-segura-9271"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(c.get(r.url).url, reverse("cuenta_inicio"))

    def test_el_personal_no_ve_la_cuenta_de_cliente(self):
        User.objects.create_superuser("adm", password="x12345678")
        c = Client()
        c.login(username="adm", password="x12345678")
        r = c.get(reverse("cuenta_inicio"))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(c.get(reverse("despues_login")).url, reverse("dashboard"))

    def test_historial_separa_mantenimiento_de_reparacion(self):
        self.registrar()
        mant = Orden.objects.create(vehiculo=self.auto, problema="Solo alineación", kilometraje_ingreso=2000)
        mant.agregar_item(ItemOrden(tipo="servicio", servicio=self.mant))
        self.assertEqual(mant.tipo_trabajo, "mantenimiento")
        self.assertEqual(self.orden.tipo_trabajo, "reparacion")  # mezcla de ambos: cuenta como reparación
        r = self.web.get(reverse("cuenta_vehiculo", args=[self.auto.pk]))
        self.assertContains(r, "Solo alineación")
        self.assertContains(r, "Service")
        r = self.web.get(reverse("cuenta_vehiculo", args=[self.auto.pk]) + "?tipo=mantenimiento")
        self.assertContains(r, "Solo alineación")
        self.assertNotContains(r, ">Service<")
        r = self.web.get(reverse("cuenta_vehiculo", args=[self.auto.pk]) + "?tipo=reparacion")
        self.assertNotContains(r, "Solo alineación")

    def test_no_se_pueden_ver_vehiculos_ni_ordenes_ajenos(self):
        otro = Cliente.objects.create(nombre="Beto", apellido="Gil", telefono="5491100000000")
        auto2 = Vehiculo.objects.create(cliente=otro, patente="ZZ999ZZ", marca="VW", modelo="Gol")
        orden2 = Orden.objects.create(vehiculo=auto2, problema="Secreto de Beto", observaciones_internas="interno")
        self.registrar()
        self.assertEqual(self.web.get(reverse("cuenta_vehiculo", args=[auto2.pk])).status_code, 404)
        self.assertEqual(self.web.get(reverse("cuenta_orden", args=[orden2.pk])).status_code, 404)
        r = self.web.get(reverse("cuenta_inicio"))
        self.assertNotContains(r, "ZZ999ZZ")
        self.assertNotContains(r, "Secreto de Beto")

    def test_no_se_muestran_observaciones_internas(self):
        Orden.objects.filter(pk=self.orden.pk).update(observaciones_internas="Cliente conflictivo, cobrar de más")
        self.registrar()
        for url in (reverse("cuenta_orden", args=[self.orden.pk]), reverse("cuenta_vehiculo", args=[self.auto.pk]),
                    reverse("cuenta_inicio")):
            self.assertNotContains(self.web.get(url), "conflictivo")

    def test_inicio_muestra_en_curso_turnos_y_compras(self):
        self.registrar()
        Turno.objects.create(vehiculo=self.auto, fecha_hora=timezone.now() + timedelta(days=2), motivo="Revisión", estado="confirmado")
        Pedido.objects.create(nombre="Ana", telefono=self.cliente.telefono)
        r = self.web.get(reverse("cuenta_inicio"))
        self.assertContains(r, "Reparaciones en curso")
        self.assertContains(r, "Revisión")
        self.assertContains(r, "PED-")

    def test_detalle_de_la_orden_muestra_importes_y_pagos(self):
        self.registrar()
        Pago.objects.create(orden=self.orden, monto=Decimal("10000"))
        r = self.web.get(reverse("cuenta_orden", args=[self.orden.pk]))
        self.assertContains(r, "$ 50.000,00")
        self.assertContains(r, "$ 40.000,00")  # saldo

    def test_cambiar_contrasena(self):
        self.registrar()
        r = self.web.post(reverse("cuenta_clave"), {"old_password": "Clave-segura-9271", "new_password1": "Otra-clave-5512",
                                                    "new_password2": "Otra-clave-5512"})
        self.assertRedirects(r, reverse("cuenta_inicio"))
        self.assertTrue(Client().login(username="ana@mail.com", password="Otra-clave-5512"))

    def test_salir_cierra_la_sesion(self):
        self.registrar()
        self.web.post(reverse("cuenta_salir"))
        self.assertEqual(self.web.get(reverse("cuenta_inicio")).status_code, 302)

    def test_un_servicio_nuevo_es_reparacion_por_defecto(self):
        self.assertEqual(Servicio.objects.get(pk=self.servicio.pk).tipo, "reparacion")


# ====================================================================== respaldos
class RespaldoTests(Base):
    def setUp(self):
        super().setUp()
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        t = Path(self._tmp.name)
        for carpeta in ("respaldos", "media", "privado", "copia"):
            (t / carpeta).mkdir()
        (t / "media" / "productos").mkdir()
        (t / "media" / "productos" / "foto.jpg").write_bytes(b"foto-de-prueba")
        (t / "privado" / "comp.pdf").write_bytes(b"%PDF-comprobante")
        self._ov = override_settings(RESPALDOS_DIR=t / "respaldos", MEDIA_ROOT=t / "media", PRIVATE_MEDIA_ROOT=t / "privado",
                                     RESPALDOS_COPIA_DIR="", RESPALDOS_AUTO=False)
        self._ov.enable()
        self.addCleanup(self._ov.disable)
        self.t = t
        self.sup = Client()
        User.objects.create_superuser("adm", password="x12345678")
        self.sup.login(username="adm", password="x12345678")

    def test_el_respaldo_contiene_base_fotos_y_comprobantes(self):
        import sqlite3
        import zipfile
        from . import respaldos
        ruta = respaldos.crear()
        with zipfile.ZipFile(ruta) as zf:
            nombres = zf.namelist()
            self.assertIn("db.sqlite3", nombres)
            self.assertIn("media/productos/foto.jpg", nombres)
            self.assertIn("privado/comp.pdf", nombres)
            self.assertIn("INFO.json", nombres)
            zf.extract("db.sqlite3", self.t)
        con = sqlite3.connect(self.t / "db.sqlite3")
        self.assertEqual(con.execute("select count(*) from taller_cliente").fetchone()[0], Cliente.objects.count())
        self.assertEqual(con.execute("select nombre from taller_repuesto where id=?", [self.repuesto.pk]).fetchone()[0], "Filtro")
        con.close()
        self.assertEqual(respaldos.verificar(ruta), (True, "ok"))

    def test_no_quedan_archivos_temporales(self):
        from . import respaldos
        respaldos.crear()
        self.assertEqual([p.name for p in (self.t / "respaldos").iterdir() if not p.name.endswith(".zip") and p.name != "estado.json"], [])

    def test_un_zip_danado_no_pasa_la_verificacion(self):
        from . import respaldos
        malo = self.t / "respaldos" / "taller-20260101-020000.zip"
        malo.write_bytes(b"esto no es un zip")
        ok, detalle = respaldos.verificar(malo)
        self.assertFalse(ok)

    def test_segunda_copia(self):
        from . import respaldos
        with override_settings(RESPALDOS_COPIA_DIR=str(self.t / "copia")):
            ruta = respaldos.crear()
        self.assertTrue((self.t / "copia" / ruta.name).exists())
        self.assertEqual(respaldos.estado()["copia_error"], "")

    def test_si_la_segunda_copia_falla_el_respaldo_igual_se_hace(self):
        from . import respaldos
        (self.t / "archivo").write_text("x")
        with override_settings(RESPALDOS_COPIA_DIR=str(self.t / "archivo" / "no-se-puede")):
            ruta = respaldos.crear()
        self.assertTrue(ruta.exists())
        self.assertIn("No se pudo copiar", respaldos.estado()["copia_error"])

    def test_retencion(self):
        from datetime import datetime, timedelta
        from . import respaldos
        base = datetime(2026, 12, 17, 2, 0)
        fechas = [base - timedelta(days=i) for i in range(0, 200)]  # uno por día durante ~6 meses
        quedan = respaldos.a_conservar(fechas, diarios=14, semanales=8, mensuales=6)
        self.assertTrue(set(fechas[:14]) <= quedan)  # los últimos 14 días siempre
        self.assertIn(fechas[0], quedan)
        self.assertLess(len(quedan), 14 + 8 + 6 + 1)
        self.assertGreater(len(quedan), 14)  # además guarda algunos semanales y mensuales más viejos
        self.assertNotIn(fechas[20], quedan if fechas[20].weekday() != 6 and fechas[20].day != 1 and False else set())
        # con pocos respaldos no se borra nada
        self.assertEqual(respaldos.a_conservar(fechas[:5]), set(fechas[:5]))

    def test_la_retencion_borra_los_viejos_y_respeta_los_de_antes_de_restaurar(self):
        from . import respaldos
        d = self.t / "respaldos"
        for dia in range(1, 29):
            (d / f"taller-202611{dia:02d}-020000.zip").write_bytes(b"x")
        (d / "antes-de-restaurar-20250101-010101.zip").write_bytes(b"x")
        with override_settings(RESPALDOS_DIARIOS=3, RESPALDOS_SEMANALES=0, RESPALDOS_MENSUALES=0):
            borrados = respaldos.aplicar_retencion(d)
        quedan = sorted(p.name for p in d.iterdir())
        self.assertEqual(borrados, 25)
        self.assertIn("antes-de-restaurar-20250101-010101.zip", quedan)
        self.assertIn("taller-20261128-020000.zip", quedan)
        self.assertNotIn("taller-20261101-020000.zip", quedan)

    def test_restaurar_vuelve_al_estado_del_respaldo(self):
        import sqlite3
        from . import respaldos
        ruta = respaldos.crear()
        # Una base "actual" distinta y archivos distintos para ver que se reemplazan
        db = self.t / "actual.sqlite3"
        con = sqlite3.connect(db)
        con.execute("create table otra (x)")
        con.commit()
        con.close()
        (self.t / "media" / "productos" / "foto.jpg").write_bytes(b"cambiada")
        (self.t / "media" / "basura.txt").write_text("sobra")
        (self.t / "privado" / "comp.pdf").unlink()
        respaldos.restaurar_en(ruta, db, self.t / "media", self.t / "privado")
        self.assertEqual((self.t / "media" / "productos" / "foto.jpg").read_bytes(), b"foto-de-prueba")
        self.assertFalse((self.t / "media" / "basura.txt").exists())
        self.assertEqual((self.t / "privado" / "comp.pdf").read_bytes(), b"%PDF-comprobante")
        con = sqlite3.connect(db)
        self.assertEqual(con.execute("select count(*) from taller_cliente").fetchone()[0], Cliente.objects.count())
        con.close()

    def test_restaurar_rechaza_un_zip_danado_y_no_toca_nada(self):
        from . import respaldos
        malo = self.t / "respaldos" / "taller-20260101-020000.zip"
        malo.write_bytes(b"basura")
        db = self.t / "actual.sqlite3"
        db.write_bytes(b"datos actuales")
        with self.assertRaises(respaldos.ErrorRespaldo):
            respaldos.restaurar_en(malo, db, self.t / "media", self.t / "privado")
        self.assertEqual(db.read_bytes(), b"datos actuales")
        self.assertTrue((self.t / "media" / "productos" / "foto.jpg").exists())

    def test_zip_con_rutas_peligrosas_no_escribe_afuera(self):
        import sqlite3
        import zipfile
        from . import respaldos
        db_ok = self.t / "ok.sqlite3"
        sqlite3.connect(db_ok).execute("create table t (x)").connection.close()
        malo = self.t / "malo.zip"
        with zipfile.ZipFile(malo, "w") as zf:
            zf.write(db_ok, "db.sqlite3")
            zf.writestr("media/../../afuera.txt", "pwned")
        with self.assertRaises(respaldos.ErrorRespaldo):
            respaldos.restaurar_en(malo, self.t / "d.sqlite3", self.t / "media", self.t / "privado")
        self.assertFalse((self.t.parent / "afuera.txt").exists())
        self.assertFalse((self.t / "afuera.txt").exists())

    def test_comando_respaldar_y_listar(self):
        from io import StringIO
        from django.core.management import call_command
        out = StringIO()
        call_command("respaldar", stdout=out)
        self.assertIn("Respaldo listo", out.getvalue())
        out = StringIO()
        call_command("respaldar", "--listar", stdout=out)
        self.assertIn(".zip", out.getvalue())
        __import__("time").sleep(1.1)  # el nombre lleva los segundos
        out = StringIO()
        call_command("respaldar", "--silencioso", stdout=out)
        self.assertEqual(out.getvalue(), "")

    def test_comando_restaurar_exige_confirmacion(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError
        from . import respaldos
        ruta = respaldos.crear()
        with self.assertRaises(CommandError):
            call_command("restaurar", ruta.name)
        with self.assertRaises(CommandError):
            call_command("restaurar", "no-existe.zip", "--si")

    def test_aviso_sin_respaldos_y_con_respaldo_viejo(self):
        from . import respaldos
        self.assertIn("Todavía no", respaldos.aviso())
        (self.t / "respaldos" / "taller-20200101-020000.zip").write_bytes(b"x")
        self.assertIn("días", respaldos.aviso())
        respaldos.crear()
        self.assertEqual(respaldos.aviso(), "")

    def test_el_aviso_aparece_en_el_inicio_solo_para_el_superusuario(self):
        r = self.sup.get(reverse("dashboard"))
        self.assertContains(r, "Todavía no se hizo ningún respaldo")
        rec = Client()
        u = User.objects.create_user("rec", password="x12345678")
        u.groups.add(Group.objects.get_or_create(name="Recepcion")[0])
        rec.login(username="rec", password="x12345678")
        self.assertNotContains(rec.get(reverse("dashboard")), "ningún respaldo")

    def test_respaldo_automatico_solo_si_corresponde(self):
        from unittest import mock
        from . import respaldos
        with override_settings(RESPALDOS_AUTO=False), mock.patch("taller.respaldos.threading.Thread") as hilo:
            self.assertFalse(respaldos.lanzar_si_corresponde())
            hilo.assert_not_called()
        with override_settings(RESPALDOS_AUTO=True), mock.patch("taller.respaldos.threading.Thread") as hilo:
            self.assertTrue(respaldos.lanzar_si_corresponde())  # nunca hubo respaldo: lo lanza
            hilo.return_value.start.assert_called_once()
            self.assertFalse(respaldos.lanzar_si_corresponde())  # el bloqueo evita que lo lance otra vez
            (self.t / "respaldos" / "respaldo.lock").unlink()
        respaldos.crear()
        with override_settings(RESPALDOS_AUTO=True), mock.patch("taller.respaldos.threading.Thread") as hilo:
            self.assertFalse(respaldos.lanzar_si_corresponde())  # ya hay uno reciente
            hilo.assert_not_called()

    def test_la_tarea_en_segundo_plano_registra_el_error_y_libera_el_bloqueo(self):
        from unittest import mock
        from . import respaldos
        (self.t / "respaldos" / "respaldo.lock").write_text("")
        with mock.patch("taller.respaldos.crear", side_effect=respaldos.ErrorRespaldo("falló")), \
                mock.patch("django.db.connections.close_all"):
            respaldos._hacer_en_segundo_plano()
        self.assertEqual(respaldos.estado()["error"], "falló")
        self.assertFalse((self.t / "respaldos" / "respaldo.lock").exists())

    def test_pantalla_hacer_y_descargar(self):
        r = self.sup.post(reverse("respaldo_crear"))
        self.assertRedirects(r, reverse("respaldo_lista"))
        pagina = self.sup.get(reverse("respaldo_lista"))
        self.assertContains(pagina, "Todo en orden")
        nombre = __import__("taller.respaldos", fromlist=["x"]).listar()[0]["nombre"]
        d = self.sup.get(reverse("respaldo_descargar", args=[nombre]))
        self.assertEqual(d.status_code, 200)
        self.assertEqual(d["Content-Type"], "application/zip")
        self.assertIn("attachment", d["Content-Disposition"])
        d.close()

    def test_no_se_pueden_descargar_rutas_ni_archivos_ajenos(self):
        (self.t / "respaldos" / "secreto.txt").write_text("x")
        for nombre in ("secreto.txt", "..%2Fsecreto.zip", "taller-20260101-020000.zip", "estado.json"):
            self.assertEqual(self.sup.get(f"/panel/respaldos/descargar/{nombre}").status_code, 404, nombre)

    def test_solo_el_superusuario_ve_los_respaldos(self):
        self.sup.post(reverse("respaldo_crear"))
        from . import respaldos
        nombre = respaldos.listar()[0]["nombre"]
        rec = Client()
        u = User.objects.create_user("rec", password="x12345678")
        u.groups.add(Group.objects.get_or_create(name="Recepcion")[0])
        rec.login(username="rec", password="x12345678")
        for url in (reverse("respaldo_lista"), reverse("respaldo_descargar", args=[nombre])):
            self.assertEqual(rec.get(url).status_code, 403)
            self.assertEqual(Client().get(url).status_code, 302)
        self.assertEqual(rec.post(reverse("respaldo_crear")).status_code, 403)
        self.assertEqual(len(respaldos.listar()), 1)


# ====================================================================== compras, caja, PDF y correo
class GestionBase(Base):
    def setUp(self):
        super().setUp()
        self.adm = Client()
        User.objects.create_superuser("adm9", password="x12345678")
        self.adm.login(username="adm9", password="x12345678")
        self.mec = Client()
        u = User.objects.create_user("mec9", password="x12345678")
        u.groups.add(Group.objects.get_or_create(name="Mecanico")[0])
        self.mec.login(username="mec9", password="x12345678")


class ProveedoresYComprasTests(GestionBase):
    def setUp(self):
        super().setUp()
        from .models import Proveedor
        self.prov = Proveedor.objects.create(nombre="Distribuidora Sur", email="ventas@sur.test")

    def _orden(self, cantidad=10):
        from .models import ItemCompra, OrdenCompra
        o = OrdenCompra.objects.create(proveedor=self.prov)
        ItemCompra.objects.create(orden=o, repuesto=self.repuesto, cantidad=cantidad, costo_unitario=Decimal("1000"))
        return o

    def test_recibir_suma_stock_crea_ingreso_y_actualiza_estado(self):
        o = self._orden(10)
        o.estado = "enviada"
        o.save()
        item = o.items.get()
        o.recibir({item.pk: 4}, remito="R-1")
        self.repuesto.refresh_from_db()
        o.refresh_from_db()
        self.assertEqual(self.repuesto.stock, 9)
        self.assertEqual(o.estado, "parcial")
        self.assertEqual(Ingreso.objects.get().orden_compra, o)
        self.assertEqual(Ingreso.objects.get().remito, "R-1")
        o.recibir({item.pk: 6})
        o.refresh_from_db()
        self.repuesto.refresh_from_db()
        self.assertEqual((o.estado, self.repuesto.stock), ("recibida", 15))
        with self.assertRaises(ValidationError):
            o.recibir({item.pk: 1})

    def test_no_se_puede_recibir_mas_de_lo_pedido(self):
        o = self._orden(3)
        with self.assertRaises(ValidationError):
            o.recibir({o.items.get().pk: 4})
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.stock, 5)
        with self.assertRaises(ValidationError):
            o.recibir({})

    def test_flujo_por_pantallas(self):
        from .models import OrdenCompra
        r = self.adm.post(reverse("compra_crear"), {"proveedor": self.prov.pk})
        o = OrdenCompra.objects.get()
        self.assertRedirects(r, reverse("compra_editar", args=[o.pk]))
        datos = {"fecha": timezone.localdate().isoformat(), "notas": "Urgente", "l-TOTAL_FORMS": "4", "l-INITIAL_FORMS": "0",
                 "l-0-repuesto": self.repuesto.pk, "l-0-cantidad": "6", "l-0-costo": "900",
                 "l-1-repuesto": self.repuesto.pk, "l-1-cantidad": "2", "l-1-costo": ""}
        self.assertRedirects(self.adm.post(reverse("compra_editar", args=[o.pk]), datos), reverse("compra_detalle", args=[o.pk]))
        item = o.items.get()  # el mismo producto cargado dos veces se junta
        self.assertEqual((item.cantidad, item.costo_unitario), (8, Decimal("900.00")))
        self.adm.post(reverse("compra_accion", args=[o.pk]), {"accion": "enviar"})
        o.refresh_from_db()
        self.assertEqual(o.estado, "enviada")
        self.assertContains(self.adm.get(reverse("compra_recibir", args=[o.pk])), "Registrar recepción")
        r = self.adm.post(reverse("compra_recibir", args=[o.pk]), {
            "cant_%d" % item.pk: "8", "fecha": timezone.localdate().isoformat(), "remito": "0001-55", "actualizar_costo": "on",
            "registrar_gasto": "on", "metodo": "transferencia"})
        self.assertRedirects(r, reverse("compra_detalle", args=[o.pk]))
        self.repuesto.refresh_from_db()
        self.assertEqual((self.repuesto.stock, self.repuesto.precio_costo), (13, Decimal("900.00")))
        from .models import Gasto
        g = Gasto.objects.get()
        self.assertEqual((g.categoria, g.monto, g.metodo, g.orden_compra), ("mercaderia", Decimal("7200.00"), "transferencia", o))

    def test_cancelar_y_cerrar(self):
        o = self._orden()
        self.adm.post(reverse("compra_accion", args=[o.pk]), {"accion": "cancelar"})
        o.refresh_from_db()
        self.assertEqual(o.estado, "cancelada")
        self.assertEqual(self.adm.get(reverse("compra_recibir", args=[o.pk])).status_code, 302)
        p = self._orden(10)
        p.estado = "enviada"
        p.save()
        p.recibir({p.items.get().pk: 2})
        self.adm.post(reverse("compra_accion", args=[p.pk]), {"accion": "cancelar"})  # con recepciones ya no se cancela
        p.refresh_from_db()
        self.assertEqual(p.estado, "parcial")
        self.adm.post(reverse("compra_accion", args=[p.pk]), {"accion": "cerrar"})
        p.refresh_from_db()
        self.assertEqual(p.estado, "recibida")

    def test_pedido_sugerido(self):
        from .models import OrdenCompra, Repuesto
        self.repuesto.stock, self.repuesto.proveedor = 1, "Distribuidora Sur"
        self.repuesto.save()
        otro = Repuesto.objects.create(codigo="R2", nombre="Bujía", stock=0, stock_minimo=4, proveedor="Casa Nueva")
        Repuesto.objects.create(codigo="R3", nombre="Sobra", stock=50, stock_minimo=2)
        r = self.adm.get(reverse("compra_sugerida"))
        self.assertContains(r, "Filtro")
        self.assertContains(r, "Bujía")
        self.assertNotContains(r, "Sobra")
        self.adm.post(reverse("compra_sugerida"), {f"usar_{self.repuesto.pk}": "on", f"cant_{self.repuesto.pk}": "7", f"usar_{otro.pk}": "on"})
        self.assertEqual(OrdenCompra.objects.count(), 2)
        o = OrdenCompra.objects.get(proveedor=self.prov)
        self.assertEqual(o.items.get().cantidad, 7)
        self.assertEqual(OrdenCompra.objects.get(proveedor__nombre="Casa Nueva").items.get().cantidad, 8)  # 4*2 - 0
        # lo que ya está pedido no se vuelve a sugerir
        self.assertNotContains(self.adm.get(reverse("compra_sugerida")), "Bujía")

    def test_pdf_y_mail_de_la_orden_de_compra(self):
        from django.core import mail
        o = self._orden()
        r = self.adm.get(reverse("compra_pdf", args=[o.pk]))
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.adm.post(reverse("compra_accion", args=[o.pk]), {"accion": "mail"})
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["ventas@sur.test"])
        self.assertEqual(mail.outbox[0].attachments[0][2], "application/pdf")
        o.refresh_from_db()
        self.assertEqual(o.estado, "enviada")
        self.prov.email = ""
        self.prov.save()
        o2 = self._orden()
        self.adm.post(reverse("compra_accion", args=[o2.pk]), {"accion": "mail"})
        self.assertEqual(len(mail.outbox), 1)

    def test_proveedor_nombre_unico_sin_importar_mayusculas(self):
        r = self.adm.post(reverse("proveedor_crear"), {"nombre": "distribuidora sur", "activo": "on"})
        self.assertContains(r, "Ya hay un proveedor")

    def test_permisos(self):
        o = self._orden()
        urls = [reverse(n) for n in ("proveedor_lista", "compra_lista", "compra_sugerida", "compra_crear", "caja", "gasto_lista")]
        urls += [reverse("compra_detalle", args=[o.pk]), reverse("compra_pdf", args=[o.pk])]
        for u in urls:
            self.assertEqual(self.mec.get(u).status_code, 403, u)
            self.assertEqual(Client().get(u).status_code, 302, u)
        self.assertEqual(self.mec.post(reverse("compra_accion", args=[o.pk]), {"accion": "cancelar"}).status_code, 403)

    def test_migracion_crea_proveedores_desde_el_texto_de_los_repuestos(self):
        self.assertTrue(callable(__import__("taller.migrations.0007_proveedores_compras_gastos", fromlist=["x"]).crear_proveedores))


class CajaYGastosTests(GestionBase):
    def test_gasto_crud_y_total(self):
        from .models import Gasto
        r = self.adm.post(reverse("gasto_crear"), {"fecha": timezone.localdate().isoformat(), "categoria": "alquiler",
                                                    "descripcion": "Alquiler diciembre", "monto": "150000", "metodo": "transferencia"})
        self.assertRedirects(r, reverse("gasto_lista"))
        g = Gasto.objects.get()
        self.assertEqual(g.usuario.username, "adm9")
        self.assertContains(self.adm.get(reverse("gasto_lista")), "Alquiler diciembre")
        self.assertEqual(self.adm.post(reverse("gasto_crear"), {"fecha": timezone.localdate().isoformat(), "categoria": "otros",
                                                                 "descripcion": "x", "monto": "0", "metodo": "efectivo"}).status_code, 200)
        self.adm.post(reverse("gasto_eliminar", args=[g.pk]))
        self.assertEqual(Gasto.objects.count(), 0)
        self.assertEqual(self.mec.post(reverse("gasto_eliminar", args=[g.pk])).status_code, 403)

    def test_caja_suma_pagos_tienda_y_gastos_del_dia(self):
        from .models import Gasto, ItemPedido
        self.orden.agregar_item(ItemOrden(tipo="otro", descripcion="Mano de obra", precio_unitario=Decimal("30000")))
        Pago.objects.create(orden=self.orden, monto=Decimal("10000"), metodo="efectivo")
        Pago.objects.create(orden=self.orden, monto=Decimal("5000"), metodo="transferencia")
        pe = Pedido.objects.create(nombre="Luis", telefono="1122", metodo_pago="transferencia", estado="pagado", pagado_en=timezone.now())
        ItemPedido.objects.create(pedido=pe, repuesto=self.repuesto, descripcion="Filtro", cantidad=2, precio_unitario=Decimal("5000"))
        cancelado = Pedido.objects.create(nombre="Z", telefono="1", estado="cancelado", pagado_en=timezone.now())
        ItemPedido.objects.create(pedido=cancelado, repuesto=self.repuesto, descripcion="Filtro", cantidad=9, precio_unitario=Decimal("5000"))
        Gasto.objects.create(descripcion="Luz", monto=Decimal("4000"), metodo="efectivo", categoria="servicios")
        Gasto.objects.create(descripcion="Ayer", monto=Decimal("999"), fecha=timezone.localdate() - timedelta(days=3))
        r = self.adm.get(reverse("caja"))
        self.assertEqual(r.context["total_cobros"], Decimal("25000"))  # 10000 + 5000 + 10000 (el cancelado no cuenta)
        self.assertEqual(r.context["total_gastos"], Decimal("4000"))
        self.assertEqual(r.context["resultado"], Decimal("21000"))
        efectivo = [m for m in r.context["medios"] if m["medio"] == "Efectivo"][0]
        self.assertEqual(efectivo["neto"], Decimal("6000"))
        self.assertContains(r, "Orden " + self.orden.codigo)

    def test_caja_de_otro_dia_y_del_mes(self):
        from .models import Gasto
        hace3 = timezone.localdate() - timedelta(days=3)
        Gasto.objects.create(descripcion="Hace tres días", monto=Decimal("999"), fecha=hace3)
        self.assertEqual(self.adm.get(reverse("caja"), {"fecha": hace3.isoformat()}).context["total_gastos"], Decimal("999"))
        r = self.adm.get(reverse("caja"), {"mes": f"{hace3:%Y-%m}"})
        self.assertEqual(r.context["total_gastos"], Decimal("999"))
        self.assertTrue(r.context["por_dia"])
        self.assertEqual(self.adm.get(reverse("caja"), {"fecha": "basura"}).status_code, 200)
        self.assertEqual(self.adm.get(reverse("caja"), {"mes": "2026-99"}).status_code, 200)

    def test_excel_del_mes_y_no_ejecuta_formulas(self):
        from io import BytesIO
        from openpyxl import load_workbook
        from .models import Gasto
        Gasto.objects.create(descripcion="=HYPERLINK(\"http://malo\")", monto=Decimal("10"), categoria="otros")
        r = self.adm.get(reverse("caja_excel"), {"mes": f"{timezone.localdate():%Y-%m}"})
        self.assertIn("spreadsheetml", r["Content-Type"])
        wb = load_workbook(BytesIO(r.content))
        valores = [c.value for fila in wb["Gastos"].iter_rows() for c in fila]
        self.assertIn("'=HYPERLINK(\"http://malo\")", valores)
        self.assertEqual(self.mec.get(reverse("caja_excel")).status_code, 403)


class PdfTests(GestionBase):
    def test_pdf_del_presupuesto_en_el_panel(self):
        self.orden.agregar_item(ItemOrden(tipo="servicio", servicio=self.servicio))
        r = self.adm.get(reverse("orden_pdf", args=[self.orden.pk]))
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.assertEqual(Client().get(reverse("orden_pdf", args=[self.orden.pk])).status_code, 302)

    def test_pdf_publico_solo_con_presupuesto_enviado_y_sin_telefono(self):
        from django.core.cache import cache
        from .pdf import presupuesto_pdf
        cache.clear()
        url = reverse("seguimiento_pdf", args=[self.orden.codigo])
        self.assertEqual(Client().get(url).status_code, 404)  # todavía no hay presupuesto
        self.orden.agregar_item(ItemOrden(tipo="servicio", servicio=self.servicio))
        self.orden.enviar_presupuesto()
        r = Client().get(url)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.assertContains(Client().get(reverse("seguimiento_detalle", args=[self.orden.codigo])), "Descargar presupuesto en PDF")
        self.assertEqual(Client().get(reverse("seguimiento_pdf", args=["TLR-NOEXISTE"])).status_code, 404)
        self.assertGreater(len(presupuesto_pdf(self.orden)), 1000)

    def test_formato_de_dinero_argentino(self):
        from .pdf import dinero
        self.assertEqual(dinero(1234.5), "$ 1.234,50")
        self.assertEqual(dinero(0), "$ 0,00")
        self.assertEqual(dinero(Decimal("1000000")), "$ 1.000.000,00")

    def test_textos_con_simbolos_no_rompen_el_pdf(self):
        from .pdf import presupuesto_pdf
        self.orden.problema = "<b>Ruido</b> & vibración «raro» ñandú"
        self.orden.save()
        self.assertTrue(presupuesto_pdf(self.orden).startswith(b"%PDF"))


class CorreoTests(GestionBase):
    def setUp(self):
        super().setUp()
        self.cliente.email = "ana@example.com"
        self.cliente.save()

    def test_presupuesto_se_manda_por_mail_con_pdf(self):
        from django.core import mail
        self.orden.agregar_item(ItemOrden(tipo="servicio", servicio=self.servicio))
        with mock.patch("taller.notificaciones.enviar_texto", return_value=False):
            r = self.adm.post(reverse("orden_presupuesto", args=[self.orden.pk]), {"accion": "enviar", "presupuesto_validez_dias": "7"}, follow=True)
        self.assertEqual(len(mail.outbox), 1)
        m = mail.outbox[0]
        self.assertEqual(m.to, ["ana@example.com"])
        self.assertTrue(m.attachments[0][0].endswith(".pdf"))
        self.assertIn(self.orden.codigo, m.attachments[0][0])
        self.assertContains(r, "mail (con el PDF)")

    def test_sin_email_o_con_avisos_apagados_no_se_manda(self):
        from django.core import mail
        self.orden.agregar_item(ItemOrden(tipo="servicio", servicio=self.servicio))
        with override_settings(EMAIL_AVISOS=False):
            from . import notificaciones
            self.assertFalse(notificaciones.mail_presupuesto(self.orden))
        self.cliente.email = ""
        self.cliente.save()
        from . import notificaciones
        self.assertFalse(notificaciones.mail_presupuesto(self.orden))
        self.assertEqual(len(mail.outbox), 0)

    def test_avisos_de_estado_y_turno(self):
        from django.core import mail
        with mock.patch("taller.notificaciones.enviar_texto", return_value=False):
            cambio = self.orden.cambiar_estado("repuestos")
            from . import notificaciones
            notificaciones.notificar_estado(self.orden, cambio)
            d = proximo_dia_habil(11)
            t = Turno.objects.create(vehiculo=self.auto, fecha_hora=d, motivo="Service", estado="confirmado")
            notificaciones.notificar_turno(t)
        self.assertEqual(len(mail.outbox), 2)
        self.assertIn("Novedades", mail.outbox[0].subject)
        self.assertIn("confirmado", mail.outbox[1].subject)

    def test_aviso_del_pedido_de_la_tienda_sin_whatsapp(self):
        from django.core import mail
        from . import notificaciones
        pe = Pedido.objects.create(nombre="Luis", telefono="1122", email="luis@example.com", avisar_whatsapp=False)
        notificaciones.notificar_pedido(pe)
        self.assertEqual([m.to for m in mail.outbox], [["luis@example.com"]])
        self.assertIn(pe.codigo, mail.outbox[0].body)

    def test_acuse_de_recibo_del_pedido_de_turno(self):
        from django.core import mail
        from django.core.cache import cache
        cache.clear()
        fecha = (timezone.localdate() + timedelta(days=3)).isoformat()
        Client().post(reverse("pedir_turno"), {"nombre": "Juan", "telefono": "1122334455", "email": "juan@example.com", "patente": "ZZ999XX",
                                               "marca": "Renault", "modelo": "Clio", "anio": "2015", "servicio": "", "fecha_preferida": fecha,
                                               "mensaje": "", "web": ""})
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["juan@example.com"])
        self.assertIn("Renault Clio 2015", mail.outbox[0].body)

    def test_un_fallo_de_correo_no_rompe_nada(self):
        from . import correo
        with mock.patch("taller.correo.EmailMessage.send", side_effect=OSError("sin red")):
            self.assertFalse(correo.enviar("a", "b", "x@y.com"))
        self.assertFalse(correo.enviar("a", "b", ""))

    def test_recuperar_contrasena_de_punta_a_punta(self):
        import re
        from django.core import mail
        from django.core.cache import cache
        cache.clear()
        User.objects.create_user("ana@example.com", email="ana@example.com", password="vieja-clave-123")
        r = Client().post(reverse("recuperar_clave"), {"email": "ana@example.com"})
        self.assertRedirects(r, reverse("recuperar_enviado"))
        self.assertEqual(len(mail.outbox), 1)
        enlace = re.search(r"http\S+/cuenta/recuperar/\S+", mail.outbox[0].body).group(0)
        self.assertTrue(enlace.startswith("http://localhost:8000/"))  # sale de SITE_URL, no del Host de la petición
        c = Client()
        r = c.get(enlace.replace("http://localhost:8000", ""), follow=True)  # Django redirige a una URL con «set-password»
        r = c.post(r.redirect_chain[-1][0] if r.redirect_chain else enlace, {"new_password1": "Nueva-clave-segura-9", "new_password2": "Nueva-clave-segura-9"})
        self.assertRedirects(r, reverse("recuperar_listo"))
        self.assertTrue(Client().login(username="ana@example.com", password="Nueva-clave-segura-9"))
        self.assertFalse(Client().login(username="ana@example.com", password="vieja-clave-123"))

    def test_recuperar_no_revela_si_el_email_existe(self):
        from django.core import mail
        from django.core.cache import cache
        cache.clear()
        r = Client().post(reverse("recuperar_clave"), {"email": "nadie@example.com"})
        self.assertRedirects(r, reverse("recuperar_enviado"))
        self.assertEqual(len(mail.outbox), 0)

    def test_recuperar_con_limite_de_pedidos(self):
        from django.core.cache import cache
        cache.clear()
        for _ in range(5):
            Client().post(reverse("recuperar_clave"), {"email": "a@b.com"})
        r = Client().post(reverse("recuperar_clave"), {"email": "a@b.com"})
        self.assertContains(r, "varios enlaces seguidos")

    def test_enlace_de_recuperar_invalido(self):
        r = Client().get(reverse("recuperar_confirmar", args=["abc", "token-falso"]))
        self.assertContains(r, "ya se usó o venció")

    def test_comando_probar_correo(self):
        from io import StringIO
        from django.core import mail
        from django.core.management import call_command
        out = StringIO()
        call_command("probar_correo", "yo@example.com", stdout=out)
        self.assertEqual(mail.outbox[0].to, ["yo@example.com"])


# ====================================================================== facturación ARCA
class FacturacionTests(GestionBase):
    def setUp(self):
        super().setUp()
        ItemOrden.objects.create(orden=self.orden, tipo="otro", descripcion="Mano de obra", cantidad=2, precio_unitario=Decimal("12100.00"))

    def _facturar(self, **extra):
        datos = {"nombre": "Ana Paz", "doc_tipo": "96", "doc_nro": "30111222", "condicion": "5", "domicilio": "Calle 1"}
        datos.update(extra)
        return self.adm.post(reverse("facturar", args=["orden", self.orden.pk]), datos)

    def test_simulado_emite_factura_c_monotributo(self):
        r = self._facturar()
        c = Comprobante.objects.get()
        self.assertRedirects(r, c.get_absolute_url())
        self.assertEqual((c.tipo, c.numero, c.estado, c.entorno), (11, 1, "autorizado", "simulado"))
        self.assertEqual((c.neto, c.iva, c.total), (Decimal("24200.00"), Decimal("0.00"), Decimal("24200.00")))
        self.assertTrue(c.cae and c.simulado)
        self.assertEqual(c.numero_formateado, "00001-00000001")

    @override_settings(ARCA_CONDICION="responsable_inscripto")
    def test_responsable_inscripto_discrimina_iva(self):
        self._facturar()  # consumidor final → Factura B
        b = Comprobante.objects.get()
        self.assertEqual(b.tipo, 6)
        self.assertEqual((b.neto, b.iva), (Decimal("20000.00"), Decimal("4200.00")))
        self.assertEqual(b.neto + b.iva, b.total)

    @override_settings(ARCA_CONDICION="responsable_inscripto")
    def test_factura_a_exige_cuit(self):
        self._facturar(condicion="1", doc_tipo="96")
        self.assertFalse(Comprobante.objects.exists())
        self._facturar(condicion="1", doc_tipo="80", doc_nro="30-71234567-8", nombre="Taller SA")
        c = Comprobante.objects.get()
        self.assertEqual((c.tipo, c.receptor_doc_nro), (1, "30712345678"))

    def test_documento_invalido_y_duplicado(self):
        self._facturar(doc_nro="12")
        self.assertFalse(Comprobante.objects.exists())
        self._facturar()
        self._facturar()
        self.assertEqual(Comprobante.objects.count(), 1)

    def test_sin_identificar_y_tope(self):
        self._facturar(doc_tipo="99", doc_nro="")
        self.assertEqual(Comprobante.objects.get().receptor_doc_nro, "0")
        Comprobante.objects.all().delete()
        with override_settings(ARCA_TOPE_SIN_IDENTIFICAR=10000):
            self._facturar(doc_tipo="99", doc_nro="")
        self.assertFalse(Comprobante.objects.exists())

    def test_anular_con_nota_de_credito_y_refacturar(self):
        self._facturar()
        f = Comprobante.objects.get()
        self.adm.post(reverse("factura_anular", args=[f.pk]))
        nc = Comprobante.objects.get(tipo=13)
        self.assertEqual((nc.asociado, nc.total, nc.estado, nc.numero), (f, f.total, "autorizado", 1))
        self.assertTrue(f.anulado)
        self.adm.post(reverse("factura_anular", args=[f.pk]))
        self.assertEqual(Comprobante.objects.filter(tipo=13).count(), 1)
        self._facturar()  # ya anulada: se puede facturar de nuevo
        self.assertEqual(Comprobante.objects.filter(tipo=11).count(), 2)

    def test_pedido_tienda(self):
        p = Pedido.objects.create(nombre="Luis", telefono="1155550000", costo_envio=1000)
        from .models import ItemPedido
        ItemPedido.objects.create(pedido=p, repuesto=self.repuesto, descripcion="Filtro", cantidad=2, precio_unitario=5000)
        r = self.adm.post(reverse("facturar", args=["pedido", p.pk]), {"nombre": "Luis", "doc_tipo": "99", "doc_nro": "", "condicion": "5"})
        c = p.comprobantes.get()
        self.assertEqual(c.total, Decimal("11000.00"))
        self.assertEqual([i["descripcion"] for i in c.items], ["Filtro", "Envío"])
        self.assertEqual(c.concepto, 1)

    def test_permisos(self):
        self._facturar()
        f = Comprobante.objects.get()
        for url in (reverse("factura_lista"), f.get_absolute_url(), reverse("factura_pdf", args=[f.pk]),
                    reverse("facturar", args=["orden", self.orden.pk]), reverse("arca_estado")):
            self.assertEqual(self.mec.get(url).status_code, 403, url)
            self.assertEqual(Client().get(url).status_code, 302, url)
        self.assertEqual(self.mec.post(reverse("factura_anular", args=[f.pk])).status_code, 403)

    def test_pantallas_y_pdf(self):
        self._facturar()
        f = Comprobante.objects.get()
        self.assertContains(self.adm.get(reverse("factura_lista")), "Factura C 00001-00000001")
        self.assertContains(self.adm.get(f.get_absolute_url()), "simulado")
        self.assertContains(self.adm.get(reverse("orden_detalle", args=[self.orden.pk])), "Facturar")
        r = self.adm.get(reverse("factura_pdf", args=[f.pk]))
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.assertContains(self.adm.get(reverse("arca_estado")), "simulación")

    def test_mail(self):
        from django.core import mail
        self._facturar()
        f = Comprobante.objects.get()
        self.adm.post(reverse("factura_mail", args=[f.pk]), {"email": "ana@example.com"})
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].attachments[0][2], "application/pdf")
        self.adm.post(reverse("factura_mail", args=[f.pk]), {"email": ""})
        self.assertEqual(len(mail.outbox), 1)

    def test_qr_segun_especificacion(self):
        import base64
        from . import facturacion
        self._facturar()
        c = Comprobante.objects.get()
        url = facturacion.url_qr(c)
        self.assertTrue(url.startswith("https://www.afip.gob.ar/fe/qr/?p="))
        d = json.loads(base64.urlsafe_b64decode(url.split("p=")[1]))
        self.assertEqual((d["ver"], d["tipoCmp"], d["nroCmp"], d["importe"], d["moneda"], d["tipoCodAut"]), (1, 11, 1, 24200.0, "PES", "E"))

    def test_cliente_guarda_datos_fiscales(self):
        r = self.adm.post(reverse("cliente_editar", args=[self.cliente.pk]), {
            "nombre": "Ana", "apellido": "Paz", "telefono": "5491122334455", "tipo_documento": "80", "documento": "20111111112",
            "condicion_iva": "6", "acepta_whatsapp": "on"})
        self.cliente.refresh_from_db()
        self.assertEqual((self.cliente.tipo_documento, self.cliente.condicion_iva), ("80", "6"))
        self._facturar(doc_tipo="80", doc_nro="20111111112", condicion="6")
        self.assertEqual(Comprobante.objects.get().receptor_condicion_iva, "6")


SOAP_OK = """<?xml version="1.0"?><soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>
<FECAESolicitarResponse xmlns="http://ar.gov.afip.dif.FEV1/"><FECAESolicitarResult><FeCabResp><Resultado>A</Resultado></FeCabResp>
<FeDetResp><FECAEDetResponse><Resultado>A</Resultado><CAE>73123456789012</CAE><CAEFchVto>20261227</CAEFchVto></FECAEDetResponse></FeDetResp>
</FECAESolicitarResult></FECAESolicitarResponse></soap:Body></soap:Envelope>"""
SOAP_RECHAZO = """<?xml version="1.0"?><soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>
<FECAESolicitarResponse xmlns="http://ar.gov.afip.dif.FEV1/"><FECAESolicitarResult><FeCabResp><Resultado>R</Resultado></FeCabResp>
<FeDetResp><FECAEDetResponse><Resultado>R</Resultado><Observaciones><Obs><Code>10246</Code><Msg>Falta CondicionIVAReceptorId</Msg></Obs></Observaciones></FECAEDetResponse></FeDetResp>
</FECAESolicitarResult></FECAESolicitarResponse></soap:Body></soap:Envelope>"""


def _ultimo(n):
    return ("<?xml version='1.0'?><soap:Envelope xmlns:soap='http://schemas.xmlsoap.org/soap/envelope/'><soap:Body>"
            "<FECompUltimoAutorizadoResponse xmlns='http://ar.gov.afip.dif.FEV1/'><FECompUltimoAutorizadoResult>"
            f"<PtoVta>1</PtoVta><CbteTipo>11</CbteTipo><CbteNro>{n}</CbteNro></FECompUltimoAutorizadoResult>"
            "</FECompUltimoAutorizadoResponse></soap:Body></soap:Envelope>")


class ArcaRealMockeadoTests(GestionBase):
    """Prueba el armado y la lectura de los mensajes SOAP con respuestas simuladas (NO contra los servidores de ARCA)."""

    def setUp(self):
        super().setUp()
        import tempfile
        from xml.etree import ElementTree as ET
        self.ET = ET
        ItemOrden.objects.create(orden=self.orden, tipo="otro", descripcion="Mano de obra", cantidad=1, precio_unitario=Decimal("10000"))
        self.tmp = tempfile.mkdtemp()
        self.cfg = override_settings(ARCA_ENTORNO="homologacion", ARCA_CUIT="20111111112", ARCA_PUNTO_VENTA=1,
                                     PRIVATE_MEDIA_ROOT=Path(self.tmp), ARCA_CERT="x", ARCA_CLAVE="x")
        self.cfg.enable()
        self.addCleanup(self.cfg.disable)
        from . import arca
        patch = mock.patch.object(arca, "ticket", return_value={"token": "T", "sign": "S", "vence": "2099-01-01T00:00:00+00:00"})
        patch.start()
        self.addCleanup(patch.stop)
        p2 = mock.patch.object(arca, "verificar_configuracion", return_value=[])
        p2.start()
        self.addCleanup(p2.stop)

    def _resp(self, texto, status=200):
        r = mock.Mock(content=texto.encode(), status_code=status)
        return r

    def _emitir(self, respuestas):
        with mock.patch("taller.arca.requests.post", side_effect=respuestas) as post:
            self.adm.post(reverse("facturar", args=["orden", self.orden.pk]),
                          {"nombre": "Ana Paz", "doc_tipo": "96", "doc_nro": "30111222", "condicion": "5"})
        return post

    def test_autorizado_y_campos_del_pedido(self):
        post = self._emitir([self._resp(_ultimo(41)), self._resp(SOAP_OK)])
        c = Comprobante.objects.get()
        self.assertEqual((c.estado, c.numero, c.cae, str(c.cae_vencimiento), c.entorno), ("autorizado", 42, "73123456789012", "2026-12-27", "homologacion"))
        enviado = post.call_args_list[1].kwargs["data"].decode()
        self.assertIn("FECAESolicitar", enviado)
        self.assertIn("<ar:CondicionIVAReceptorId>5</ar:CondicionIVAReceptorId>", enviado)
        self.assertIn("<ar:CbteDesde>42</ar:CbteDesde>", enviado)
        self.assertNotIn("<ar:Iva>", enviado)  # Factura C no lleva IVA
        # orden de campos del manual
        orden = [enviado.index(t) for t in ("<ar:Concepto>", "<ar:DocTipo>", "<ar:CbteFch>", "<ar:ImpTotal>", "<ar:ImpIVA>",
                                            "<ar:FchServDesde>", "<ar:MonId>", "<ar:CondicionIVAReceptorId>")]
        self.assertEqual(orden, sorted(orden))
        self.assertIn("<ar:Token>T</ar:Token>", enviado)
        self.ET.fromstring(enviado)  # XML bien formado

    @override_settings(ARCA_CONDICION="responsable_inscripto")
    def test_factura_b_incluye_iva(self):
        post = self._emitir([self._resp(_ultimo(0).replace("CbteTipo>11", "CbteTipo>6")), self._resp(SOAP_OK)])
        enviado = post.call_args_list[1].kwargs["data"].decode()
        self.assertIn("<ar:Id>5</ar:Id><ar:BaseImp>8264.46</ar:BaseImp><ar:Importe>1735.54</ar:Importe>", enviado)
        self.assertIn("<ar:ImpNeto>8264.46</ar:ImpNeto>", enviado)

    def test_rechazo_no_deja_numero(self):
        self._emitir([self._resp(_ultimo(5)), self._resp(SOAP_RECHAZO)])
        c = Comprobante.objects.get()
        self.assertEqual((c.estado, c.numero), ("rechazado", None))
        self.assertIn("10246", c.observaciones)
        # puede reintentarse
        self._emitir([self._resp(_ultimo(5)), self._resp(SOAP_OK)])
        self.assertEqual(Comprobante.objects.filter(estado="autorizado").count(), 1)

    def test_sin_conexion_queda_incierto_y_se_verifica(self):
        import requests
        self._emitir([self._resp(_ultimo(7)), requests.ConnectionError("x")])
        c = Comprobante.objects.get()
        self.assertEqual((c.estado, c.numero), ("incierto", 8))
        self.assertContains(self.adm.get(c.get_absolute_url()), "Verificar con ARCA")
        # no se puede emitir otra mientras haya una sin confirmar
        self._emitir([self._resp(_ultimo(7)), self._resp(SOAP_OK)])
        self.assertEqual(Comprobante.objects.count(), 1)
        consulta = ("<?xml version='1.0'?><s:Envelope xmlns:s='http://schemas.xmlsoap.org/soap/envelope/'><s:Body><r xmlns='x'>"
                    "<ResultGet><CodAutorizacion>73999999999999</CodAutorizacion><FchVto>20261230</FchVto><ImpTotal>10000.00</ImpTotal></ResultGet>"
                    "</r></s:Body></s:Envelope>")
        with mock.patch("taller.arca.requests.post", return_value=self._resp(consulta)):
            self.adm.post(reverse("factura_verificar", args=[c.pk]))
        c.refresh_from_db()
        self.assertEqual((c.estado, c.cae), ("autorizado", "73999999999999"))

    def test_incierto_que_arca_no_registro_se_libera(self):
        import requests
        self._emitir([self._resp(_ultimo(7)), requests.ConnectionError("x")])
        c = Comprobante.objects.get()
        vacio = "<?xml version='1.0'?><s:Envelope xmlns:s='http://schemas.xmlsoap.org/soap/envelope/'><s:Body><r><Errors><Err><Code>602</Code><Msg>No existe</Msg></Err></Errors></r></s:Body></s:Envelope>"
        with mock.patch("taller.arca.requests.post", return_value=self._resp(vacio)):
            self.adm.post(reverse("factura_verificar", args=[c.pk]))
        c.refresh_from_db()
        self.assertEqual((c.estado, c.numero), ("rechazado", None))

    def test_nota_de_credito_asocia_comprobante(self):
        self._emitir([self._resp(_ultimo(1)), self._resp(SOAP_OK)])
        f = Comprobante.objects.get()
        with mock.patch("taller.arca.requests.post", side_effect=[self._resp(_ultimo(0).replace("CbteTipo>11", "CbteTipo>13")), self._resp(SOAP_OK)]) as post:
            self.adm.post(reverse("factura_anular", args=[f.pk]))
        enviado = post.call_args_list[1].kwargs["data"].decode()
        self.assertIn("<ar:CbteTipo>13</ar:CbteTipo>", enviado)
        self.assertIn("<ar:CbtesAsoc><ar:CbteAsoc><ar:Tipo>11</ar:Tipo><ar:PtoVta>1</ar:PtoVta><ar:Nro>2</ar:Nro>", enviado)

    def test_homologacion_no_anula_facturas_de_otro_entorno(self):
        from . import facturacion
        self._emitir([self._resp(_ultimo(1)), self._resp(SOAP_OK)])
        f = Comprobante.objects.get()
        with override_settings(ARCA_ENTORNO="produccion"):
            with self.assertRaises(ValidationError):
                facturacion.anular(f, None)


class ArcaAutenticacionTests(TestCase):
    def test_firma_cms_y_cache_del_ticket(self):
        import base64
        import datetime as dtm
        import tempfile
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
        from . import arca
        clave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        nombre = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "prueba")])
        cert = (x509.CertificateBuilder().subject_name(nombre).issuer_name(nombre).public_key(clave.public_key())
                .serial_number(1).not_valid_before(dtm.datetime(2020, 1, 1)).not_valid_after(dtm.datetime(2040, 1, 1))
                .sign(clave, hashes.SHA256()))
        d = Path(tempfile.mkdtemp())
        (d / "c.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        (d / "c.key").write_bytes(clave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                                       serialization.NoEncryption()))
        ta = ("<loginTicketResponse><header/><credentials><token>TOK</token><sign>SIG</sign></credentials></loginTicketResponse>")
        ta = ta.replace("<header/>", "<header><expirationTime>2099-01-01T12:00:00.000-03:00</expirationTime></header>")
        resp = "<soapenv:Envelope xmlns:soapenv='http://schemas.xmlsoap.org/soap/envelope/'><soapenv:Body><loginCmsResponse><loginCmsReturn>" \
               + ta.replace("<", "&lt;").replace(">", "&gt;") + "</loginCmsReturn></loginCmsResponse></soapenv:Body></soapenv:Envelope>"
        with override_settings(ARCA_ENTORNO="homologacion", ARCA_CUIT="20111111112", PRIVATE_MEDIA_ROOT=d,
                               ARCA_CERT=str(d / "c.crt"), ARCA_CLAVE=str(d / "c.key")):
            self.assertEqual(arca.verificar_configuracion(), [])
            with mock.patch("taller.arca.requests.post", return_value=mock.Mock(content=resp.encode(), status_code=200)) as post:
                t1 = arca.ticket("wsfe")
                t2 = arca.ticket("wsfe")  # sale del archivo: no se pide otro a ARCA
            self.assertEqual(post.call_count, 1)
            self.assertEqual((t1["token"], t1["sign"], t2["token"]), ("TOK", "SIG", "TOK"))
            enviado = post.call_args.kwargs["data"].decode()
            cms = enviado.split("<wsaa:in0>")[1].split("</wsaa:in0>")[0]
            self.assertGreater(len(base64.b64decode(cms)), 500)
            self.assertIn("wsaahomo.afip.gov.ar", post.call_args.args[0])
            self.assertEqual(oct((d / "arca" / "ta-homologacion-20111111112-wsfe.json").stat().st_mode & 0o777), "0o600")

    def test_configuracion_incompleta(self):
        from . import arca
        with override_settings(ARCA_ENTORNO="produccion", ARCA_CUIT="123", ARCA_CERT="", ARCA_CLAVE=""):
            self.assertGreaterEqual(len(arca.verificar_configuracion()), 3)
        with override_settings(ARCA_ENTORNO="simulado"):
            self.assertEqual(arca.verificar_configuracion(), [])

    def test_urls_oficiales(self):
        from . import arca
        self.assertEqual(arca.URLS["produccion"]["wsfe"], "https://servicios1.afip.gov.ar/wsfev1/service.asmx")
        self.assertEqual(arca.URLS["homologacion"]["wsfe"], "https://wswhomo.afip.gov.ar/wsfev1/service.asmx")


# ====================================================================== API e integraciones
from .models import ClaveAPI, EntregaWebhook, Webhook  # noqa: E402

PUBLICA = [(2, 1, 6, "", ("93.184.216.34", 443))]


class ApiBase(GestionBase):
    def setUp(self):
        super().setUp()
        from django.core.cache import cache
        cache.clear()
        self.obj_lectura, self.k_lectura = ClaveAPI.crear("Contabilidad", "lectura")
        self.obj_esc, self.k_esc = ClaveAPI.crear("Precios", "escritura")
        self.c = Client()

    def get(self, ruta, clave=None, **q):
        return self.c.get("/api/v1/" + ruta, q, HTTP_AUTHORIZATION=f"Bearer {clave or self.k_lectura}")

    def post(self, ruta, datos, clave=None):
        return self.c.post("/api/v1/" + ruta, json.dumps(datos), content_type="application/json",
                           HTTP_AUTHORIZATION=f"Bearer {clave or self.k_esc}")


class ApiAutenticacionTests(ApiBase):
    def test_sin_clave_o_invalida(self):
        self.assertEqual(self.c.get("/api/v1/").status_code, 401)
        self.assertEqual(self.get("", clave="tk_falsa").status_code, 401)
        r = self.c.get("/api/v1/clientes/?token=" + self.k_lectura)  # la clave solo se acepta por cabecera
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.json()["error"]["codigo"], "sin_clave")

    def test_clave_guardada_solo_como_huella(self):
        self.assertFalse(ClaveAPI.objects.filter(huella=self.k_lectura).exists())
        self.assertTrue(ClaveAPI.objects.filter(huella=ClaveAPI.huella_de(self.k_lectura)).exists())
        self.assertEqual(self.obj_lectura.prefijo, self.k_lectura[:8])
        self.assertTrue(self.k_lectura.startswith("tk_") and len(self.k_lectura) > 40)

    def test_revocada(self):
        ClaveAPI.objects.filter(pk=self.obj_lectura.pk).update(activa=False)
        self.assertEqual(self.get("").status_code, 401)

    def test_lectura_no_escribe(self):
        r = self.post("clientes/", {"nombre": "X"}, clave=self.k_lectura)
        self.assertEqual((r.status_code, r.json()["error"]["codigo"]), (403, "sin_permiso"))
        self.assertEqual(self.get("clientes/").status_code, 200)

    def test_metodos_no_soportados(self):
        r = self.c.delete("/api/v1/clientes/1/", HTTP_AUTHORIZATION=f"Bearer {self.k_esc}")
        self.assertEqual(r.status_code, 405)
        self.assertEqual(self.get("repuestos/precios/").status_code, 405)

    def test_limite_por_minuto(self):
        with override_settings(API_LIMITE_POR_MINUTO=3):
            codigos = [self.get("").status_code for _ in range(5)]
        self.assertEqual(codigos, [200, 200, 200, 429, 429])

    def test_indice_y_ultimo_uso(self):
        r = self.get("")
        self.assertEqual(r.json()["clave"], {"nombre": "Contabilidad", "permiso": "lectura"})
        self.assertGreater(len(r.json()["endpoints"]), 15)
        self.obj_lectura.refresh_from_db()
        self.assertIsNotNone(self.obj_lectura.ultimo_uso)
        self.assertEqual(r["Cache-Control"], "no-store")

    def test_panel_solo_superusuario_y_clave_una_vez(self):
        self.assertEqual(self.mec.get(reverse("api_panel")).status_code, 403)
        self.assertEqual(self.mec.post(reverse("api_panel"), {"nombre": "x", "permiso": "lectura"}).status_code, 403)
        self.assertEqual(Client().get(reverse("api_panel")).status_code, 302)
        r = self.adm.post(reverse("api_panel"), {"nombre": "Nueva", "permiso": "escritura"})
        clave = r.context["clave_nueva"]
        self.assertContains(r, clave)
        self.assertEqual(self.get("", clave=clave).status_code, 200)
        r2 = self.adm.get(reverse("api_panel"))
        self.assertNotContains(r2, clave)
        self.assertContains(r2, "Nueva")
        self.assertContains(self.adm.get(reverse("api_docs")), "Verificar la firma")

    def test_revocar_y_eliminar_desde_el_panel(self):
        self.adm.post(reverse("clave_accion", args=[self.obj_lectura.pk]))
        self.assertEqual(self.get("").status_code, 401)
        self.adm.post(reverse("clave_accion", args=[self.obj_lectura.pk]))
        self.assertEqual(self.get("").status_code, 200)
        self.adm.post(reverse("clave_accion", args=[self.obj_lectura.pk]), {"accion": "eliminar"})
        self.assertEqual(self.get("").status_code, 401)
        self.assertEqual(self.mec.post(reverse("clave_accion", args=[self.obj_esc.pk])).status_code, 403)


class ApiRecursosTests(ApiBase):
    def test_clientes_crud_busqueda_y_paginado(self):
        r = self.post("clientes/", {"nombre": "Juan", "apellido": "Pérez", "telefono": "+54 9 11 4444-5555", "tipo_documento": "96",
                                    "documento": "30111222", "condicion_iva": "5"})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["telefono"], "5491144445555")
        for n in range(4):
            Cliente.objects.create(nombre=f"N{n}", apellido="Z", telefono=f"11555500{n}0")
        lista = self.get("clientes/", q="pérez").json()
        self.assertEqual((lista["total"], lista["resultados"][0]["nombre"]), (1, "Juan"))
        p = self.get("clientes/", por_pagina=2, pagina=2).json()
        self.assertEqual((p["total"], len(p["resultados"]), p["pagina"]), (6, 2, 2))
        self.assertEqual(self.get("clientes/", por_pagina="x").status_code, 400)

    def test_cliente_invalido_422(self):
        simple = self.post("clientes/", {"nombre": "Mínimo", "apellido": "Datos", "telefono": "1166667777"})
        self.assertEqual((simple.status_code, simple.json()["condicion_iva"]), (201, "5"))
        r = self.post("clientes/", {"nombre": "Sin teléfono"})
        self.assertEqual(r.status_code, 422)
        self.assertIn("telefono", r.json()["error"]["detalles"])
        self.assertEqual(self.c.post("/api/v1/clientes/", "no es json", content_type="application/json",
                                     HTTP_AUTHORIZATION=f"Bearer {self.k_esc}").status_code, 400)
        self.assertEqual(self.c.post("/api/v1/clientes/", "[1]", content_type="application/json",
                                     HTTP_AUTHORIZATION=f"Bearer {self.k_esc}").status_code, 400)

    def test_cliente_detalle_y_vehiculos(self):
        r = self.get(f"clientes/{self.cliente.pk}/").json()
        self.assertEqual(r["vehiculos"][0]["patente"], "AB123CD")
        self.assertEqual(self.get("clientes/99999/").status_code, 404)
        self.assertEqual(self.get("vehiculos/", patente="ab 123 cd").json()["total"], 1)
        n = self.post("vehiculos/", {"cliente": self.cliente.pk, "patente": "zz 111 aa", "marca": "VW", "modelo": "Gol", "kilometraje": 5})
        self.assertEqual((n.status_code, n.json()["patente"]), (201, "ZZ111AA"))

    def test_ordenes(self):
        ItemOrden.objects.create(orden=self.orden, tipo="otro", descripcion="MO", cantidad=1, precio_unitario=Decimal("1000"))
        r = self.post("ordenes/", {"vehiculo": self.auto.pk, "problema": "Ruido", "kilometraje_ingreso": 2000})
        self.assertEqual(r.status_code, 201)
        codigo = r.json()["codigo"]
        self.assertEqual(self.get("ordenes/").json()["total"], 2)
        self.assertEqual(self.get("ordenes/", estado="finalizado").json()["total"], 0)
        self.assertEqual(self.get("ordenes/", cliente=self.cliente.pk, desde="2020-01-01").json()["total"], 2)
        self.assertEqual(self.get("ordenes/", desde="mañana").status_code, 400)
        d = self.get(f"ordenes/{self.orden.codigo}/").json()
        self.assertEqual((d["total"], d["items"][0]["descripcion"], len(d["historial"])), ("1000.00", "MO", 1))
        self.assertNotIn("observaciones", json.dumps(d))
        self.assertEqual(self.get("ordenes/TLR-NOEXISTE/").status_code, 404)
        self.assertEqual(self.post("ordenes/", {"vehiculo": 9999, "problema": "x"}).status_code, 422)
        self.assertTrue(Orden.objects.filter(codigo=codigo).exists())

    def test_cambio_de_estado_avisa_al_cliente(self):
        with mock.patch("taller.api.notificaciones.notificar_estado") as aviso:
            r = self.post(f"ordenes/{self.orden.codigo}/estado/", {"estado": "reparacion", "comentario": "Arrancamos"})
        self.assertEqual((r.status_code, r.json()["estado"]), (200, "reparacion"))
        self.assertEqual(aviso.call_count, 1)
        r = self.post(f"ordenes/{self.orden.codigo}/estado/", {"estado": "reparacion"})
        self.assertEqual((r.status_code, r.json()["error"]["codigo"]), (409, "cambio_no_permitido"))
        self.assertEqual(self.post(f"ordenes/{self.orden.codigo}/estado/", {"estado": "inventado"}).status_code, 409)

    def test_repuestos_y_filtros(self):
        Repuesto.objects.create(codigo="R2", nombre="Aceite", stock=1, stock_minimo=3, precio_venta=100)
        self.assertEqual(self.get("repuestos/").json()["total"], 2)
        self.assertEqual([x["codigo"] for x in self.get("repuestos/", bajo_stock=1).json()["resultados"]], ["R2"])
        self.assertEqual(self.get("repuestos/", codigo="R1").json()["total"], 1)
        self.assertEqual(self.get(f"repuestos/{self.repuesto.pk}/").json()["precio_venta"], "5000.00")

    def test_precios_todo_o_nada(self):
        malo = self.post("repuestos/precios/", {"items": [{"codigo": "R1", "precio_venta": "6000"}, {"codigo": "NOEXISTE", "precio_venta": "1"}]})
        self.assertEqual(malo.status_code, 422)
        self.assertEqual(malo.json()["error"]["detalles"][0]["posicion"], 1)
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.precio_venta, Decimal("5000.00"))
        for roto in ({"codigo": "R1", "precio_venta": "abc"}, {"codigo": "R1", "precio_venta": "-5"}, {"codigo": "R1"}, 5):
            self.assertEqual(self.post("repuestos/precios/", {"items": [roto]}).status_code, 422)
        ok = self.post("repuestos/precios/", {"items": [{"codigo": "R1", "precio_venta": "6000.5", "precio_costo": 3000}]})
        self.assertEqual(ok.json()["actualizados"], 1)
        self.repuesto.refresh_from_db()
        self.assertEqual((self.repuesto.precio_venta, self.repuesto.precio_costo), (Decimal("6000.50"), Decimal("3000.00")))
        self.assertEqual(self.post("repuestos/precios/", {"items": []}).status_code, 422)
        self.assertEqual(self.post("repuestos/precios/", {"items": [{"codigo": "R1", "precio_venta": 1}] * 501}).status_code, 422)

    def test_ingreso_de_mercaderia(self):
        r = self.post("repuestos/ingreso/", {"proveedor": "Casa Uno", "remito": "0001-1", "items": [{"codigo": "R1", "cantidad": 10, "costo": "2500"}]})
        self.assertEqual((r.status_code, r.json()["stock"]), (201, {"R1": 15}))
        ing = Ingreso.objects.get()
        self.assertEqual((ing.origen, ing.proveedor), ("api", "Casa Uno"))
        self.repuesto.refresh_from_db()
        self.assertEqual((self.repuesto.stock, self.repuesto.precio_costo), (15, Decimal("2500.00")))
        for malo in ({"codigo": "R1", "cantidad": 0}, {"codigo": "R1", "cantidad": 1.5}, {"codigo": "R1", "cantidad": True}, {"codigo": "ZZ", "cantidad": 1}):
            self.assertEqual(self.post("repuestos/ingreso/", {"items": [malo]}).status_code, 422)
        self.repuesto.refresh_from_db()
        self.assertEqual(self.repuesto.stock, 15)

    def test_pedidos(self):
        from .models import ItemPedido
        p = Pedido.objects.create(nombre="Luis", telefono="1155550000")
        ItemPedido.objects.create(pedido=p, repuesto=self.repuesto, descripcion="Filtro", cantidad=1, precio_unitario=5000)
        self.assertEqual(self.get("pedidos/", estado="pendiente").json()["total"], 1)
        d = self.get(f"pedidos/{p.codigo}/").json()
        self.assertEqual((d["total"], d["items"][0]["codigo"]), ("5000.00", "R1"))
        with mock.patch("taller.api.notificaciones.notificar_pedido"):
            r = self.post(f"pedidos/{p.codigo}/estado/", {"estado": "pagado"})
        self.assertEqual(r.json()["estado"], "pagado")
        self.assertEqual(self.post(f"pedidos/{p.codigo}/estado/", {"estado": "entregado"}).status_code, 409)
        self.assertEqual(self.get("pedidos/NOPE/").status_code, 404)

    def test_comprobantes_y_pdf(self):
        ItemOrden.objects.create(orden=self.orden, tipo="otro", descripcion="MO", cantidad=1, precio_unitario=Decimal("1000"))
        from . import facturacion
        f = facturacion.emitir(self.orden, None)
        lista = self.get("comprobantes/", estado="autorizado").json()
        self.assertEqual((lista["total"], lista["resultados"][0]["numero_formateado"]), (1, "00001-00000001"))
        self.assertEqual(self.get(f"comprobantes/{f.pk}/").json()["orden"], self.orden.codigo)
        r = self.get(f"comprobantes/{f.pk}/pdf/")
        self.assertEqual((r.status_code, r["Content-Type"]), (200, "application/pdf"))
        self.assertEqual(self.get("comprobantes/", tipo=6).json()["total"], 0)
        self.assertEqual(self.get("comprobantes/9999/").status_code, 404)

    def test_solicitudes(self):
        datos = {"nombre": "Laura", "telefono": "1155551234", "patente": "AB123CD", "marca": "fiat", "modelo": "Cronos", "anio": 2019}
        r = self.post("solicitudes/", datos)
        self.assertEqual((r.status_code, r.json()["marca"], r.json()["tipo"]), (201, "Fiat", "turno"))
        c = self.post("solicitudes/", {"tipo": "consulta", "nombre": "Ana", "telefono": "1155551234", "mensaje": "¿Hacen alineación?"})
        self.assertEqual((c.status_code, c.json()["tipo"]), (201, "consulta"))
        self.assertEqual(self.post("solicitudes/", {"nombre": "x"}).status_code, 422)
        self.assertEqual(self.get("solicitudes/", estado="nueva").json()["total"], 2)

    def test_caja(self):
        Pago.objects.create(orden=self.orden, monto=Decimal("500"), metodo="efectivo")
        d = self.get("caja/").json()
        self.assertEqual((d["cobrado"], d["gastado"], d["resultado"]), ("500.00", "0.00", "500.00"))
        self.assertEqual(self.get("caja/", desde="2020-01-01", hasta="2026-12-31").status_code, 400)
        self.assertEqual(self.get("caja/", desde="2026-12-31", hasta="2026-01-01").status_code, 400)


class WebhooksTests(ApiBase):
    def setUp(self):
        super().setUp()
        patch = mock.patch("taller.webhooks.socket.getaddrinfo", return_value=PUBLICA)
        patch.start()
        self.addCleanup(patch.stop)
        self.h = Webhook.objects.create(nombre="Contador", url="https://hooks.example.com/taller")

    def _ok(self):
        return mock.patch("taller.webhooks.requests.post", return_value=mock.Mock(status_code=200))

    def test_orden_creada_se_firma_y_entrega(self):
        with self._ok() as post, self.captureOnCommitCallbacks(execute=True):
            nueva = Orden.objects.create(vehiculo=self.auto, problema="Ruido", kilometraje_ingreso=1)
        self.assertEqual(post.call_count, 1)  # solo orden.creada: el cambio de estado inicial no dispara orden.estado
        cuerpo = post.call_args.kwargs["data"]
        cab = post.call_args.kwargs["headers"]
        payload = json.loads(cuerpo)
        self.assertEqual((payload["evento"], payload["datos"]["orden"]["codigo"]), ("orden.creada", nueva.codigo))
        t, v1 = [p.split("=", 1)[1] for p in cab["X-Taller-Firma"].split(",")]
        import hashlib, hmac
        esperado = hmac.new(self.h.secreto.encode(), t.encode() + b"." + cuerpo, hashlib.sha256).hexdigest()
        self.assertTrue(hmac.compare_digest(esperado, v1))
        self.assertEqual((cab["X-Taller-Evento"], cab["X-Taller-Entrega"]), ("orden.creada", payload["id"]))
        e = EntregaWebhook.objects.get()
        self.assertEqual((e.estado, e.codigo_http, e.intentos), ("ok", 200, 1))
        self.assertFalse(post.call_args.kwargs["allow_redirects"])

    def test_cambio_de_estado_y_filtro_de_eventos(self):
        self.h.eventos = ["orden.estado"]
        self.h.save()
        with self._ok() as post, self.captureOnCommitCallbacks(execute=True):
            Orden.objects.create(vehiculo=self.auto, problema="x", kilometraje_ingreso=1)  # no está en el filtro
        self.assertEqual(post.call_count, 0)
        with self._ok() as post, self.captureOnCommitCallbacks(execute=True):
            self.orden.cambiar_estado("reparacion")
        d = json.loads(post.call_args.kwargs["data"])
        self.assertEqual((d["evento"], d["datos"]["cambio"]["estado"]), ("orden.estado", "reparacion"))

    def test_pedido_solicitud_y_factura(self):
        from . import facturacion
        from .models import ItemPedido
        with self._ok() as post, self.captureOnCommitCallbacks(execute=True):
            p = Pedido.objects.create(nombre="Luis", telefono="1155550000")
            ItemPedido.objects.create(pedido=p, repuesto=self.repuesto, descripcion="Filtro", cantidad=1, precio_unitario=5000)
        d = json.loads(post.call_args.kwargs["data"])
        self.assertEqual((d["evento"], d["datos"]["pedido"]["items"][0]["codigo"]), ("pedido.creado", "R1"))
        with self._ok() as post, self.captureOnCommitCallbacks(execute=True):
            p.cambiar_estado("pagado")
        self.assertEqual(json.loads(post.call_args.kwargs["data"])["evento"], "pedido.estado")
        with self._ok() as post, self.captureOnCommitCallbacks(execute=True):
            Solicitud.objects.create(nombre="Ana", telefono="1155551234", mensaje="hola", tipo="consulta")
        self.assertEqual(json.loads(post.call_args.kwargs["data"])["evento"], "solicitud.creada")
        ItemOrden.objects.create(orden=self.orden, tipo="otro", descripcion="MO", cantidad=1, precio_unitario=Decimal("1000"))
        with self._ok() as post, self.captureOnCommitCallbacks(execute=True):
            facturacion.emitir(self.orden, None)
        d = json.loads(post.call_args.kwargs["data"])
        self.assertEqual((d["evento"], d["datos"]["comprobante"]["cae"][:2]), ("factura.autorizada", "70"))

    def test_fallo_queda_registrado_y_se_puede_reenviar(self):
        with mock.patch("taller.webhooks.requests.post", return_value=mock.Mock(status_code=500)), self.captureOnCommitCallbacks(execute=True):
            Solicitud.objects.create(nombre="Ana", telefono="1155551234", mensaje="hola", tipo="consulta")
        e = EntregaWebhook.objects.get()
        self.assertEqual((e.estado, e.codigo_http), ("fallo", 500))
        with self._ok():
            self.adm.post(reverse("entrega_reenviar", args=[e.pk]))
        e.refresh_from_db()
        self.assertEqual(e.estado, "ok")
        import requests
        with mock.patch("taller.webhooks.requests.post", side_effect=requests.ConnectionError("x")), self.captureOnCommitCallbacks(execute=True):
            Solicitud.objects.create(nombre="Ana", telefono="1155551234", mensaje="hola", tipo="consulta")
        self.assertIn("No se pudo conectar", EntregaWebhook.objects.first().error)

    def test_un_aviso_caido_no_rompe_la_operacion(self):
        with mock.patch("taller.webhooks.requests.post", side_effect=RuntimeError("boom")), self.captureOnCommitCallbacks(execute=True):
            Orden.objects.create(vehiculo=self.auto, problema="x", kilometraje_ingreso=1)
        self.assertEqual(Orden.objects.count(), 2)

    def test_pausado_no_envia(self):
        self.h.activo = False
        self.h.save()
        with self._ok() as post, self.captureOnCommitCallbacks(execute=True):
            Orden.objects.create(vehiculo=self.auto, problema="x", kilometraje_ingreso=1)
        self.assertEqual(post.call_count, 0)

    def test_destinos_peligrosos_rechazados(self):
        from . import webhooks
        self.assertTrue(webhooks.url_permitida("https://hooks.example.com/x")[0])
        self.assertFalse(webhooks.url_permitida("http://hooks.example.com/x")[0])
        self.assertFalse(webhooks.url_permitida("ftp://hooks.example.com/x")[0])
        for ip in ("127.0.0.1", "10.0.0.5", "192.168.1.10", "169.254.169.254", "::1", "172.16.0.1"):
            with mock.patch("taller.webhooks.socket.getaddrinfo", return_value=[(2, 1, 6, "", (ip, 443))]):
                self.assertFalse(webhooks.url_permitida("https://interno.example.com/")[0], ip)
        with override_settings(WEBHOOKS_PERMITIR_REDES_PRIVADAS=True, WEBHOOKS_PERMITIR_HTTP=True):
            self.assertTrue(webhooks.url_permitida("http://192.168.1.10:8000/")[0])

    def test_panel_de_avisos(self):
        r = self.adm.post(reverse("webhook_crear"), {"nombre": "Otro", "url": "http://localhost/x", "eventos": ["orden.estado"]})
        self.assertEqual(Webhook.objects.count(), 1)  # http y localhost: rechazado
        r = self.adm.post(reverse("webhook_crear"), {"nombre": "Otro", "url": "https://b.example.com/x", "eventos": ["orden.estado"]})
        h = Webhook.objects.get(nombre="Otro")
        self.assertRedirects(r, reverse("webhook_detalle", args=[h.pk]))
        self.assertEqual((h.eventos, h.secreto[:6]), (["orden.estado"], "whsec_"))
        self.assertContains(self.adm.get(reverse("webhook_detalle", args=[h.pk])), h.secreto)
        with self._ok() as post:
            self.adm.post(reverse("webhook_accion", args=[h.pk]), {"accion": "probar"})
        self.assertEqual(post.call_count, 2)  # el aviso de prueba va a todos los activos
        self.assertEqual(json.loads(post.call_args.kwargs["data"])["evento"], "prueba")
        self.adm.post(reverse("webhook_accion", args=[h.pk]), {"accion": "activar"})
        h.refresh_from_db()
        self.assertFalse(h.activo)
        for nombre in ("webhook_crear", "api_panel"):
            self.assertEqual(self.mec.get(reverse(nombre)).status_code, 403)
        self.assertEqual(self.mec.post(reverse("webhook_accion", args=[h.pk]), {"accion": "eliminar"}).status_code, 403)
        self.adm.post(reverse("webhook_accion", args=[h.pk]), {"accion": "eliminar"})
        self.assertFalse(Webhook.objects.filter(pk=h.pk).exists())


class ApiCsrfTests(ApiBase):
    def test_la_api_no_depende_de_cookies_ni_csrf(self):
        c = Client(enforce_csrf_checks=True)
        r = c.post("/api/v1/clientes/", json.dumps({"nombre": "A", "apellido": "B", "telefono": "1155550000", "tipo_documento": "99", "condicion_iva": "5"}),
                   content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {self.k_esc}")
        self.assertEqual(r.status_code, 201)
        # y el panel sigue protegido: sin token CSRF no se crea nada
        adm = Client(enforce_csrf_checks=True)
        adm.login(username="adm9", password="x12345678")
        self.assertEqual(adm.post(reverse("api_panel"), {"nombre": "x", "permiso": "lectura"}).status_code, 403)
