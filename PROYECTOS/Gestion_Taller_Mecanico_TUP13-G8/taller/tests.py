import json
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import bot
from .models import Cliente, ItemOrden, Orden, Pago, Pedido, Repuesto, Servicio, Solicitud, Turno, Vehiculo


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
        datos = {"nombre": "Juan Pérez", "telefono": "+54 9 221 555-1234", "patente": "zz 999 xx", "vehiculo": "Renault Clio",
                 "servicio": "Mecánica pesada", "fecha_preferida": fecha, "mensaje": "Pierde aceite", "web": ""}
        r = Client().post(reverse("pedir_turno"), datos)
        self.assertRedirects(r, reverse("pedir_turno"))
        s = Solicitud.objects.get()
        self.assertEqual((s.tipo, s.estado, s.patente, s.telefono), ("turno", "nueva", "ZZ999XX", "5492215551234"))

    def test_trampa_anti_robots_y_validaciones(self):
        from django.core.cache import cache
        cache.clear()
        base = {"nombre": "Bot", "telefono": "1122334455", "patente": "AAA111", "vehiculo": "x", "servicio": "", "mensaje": ""}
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
