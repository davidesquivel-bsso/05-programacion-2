"""Lógica del bot de WhatsApp. Es independiente de Meta: recibe (teléfono, texto) y devuelve la respuesta,
así se puede probar con `python manage.py probar_bot`."""
import re
import unicodedata
from datetime import datetime, timedelta

from django.conf import settings
from django.utils import timezone

from .models import Cliente, Orden, Pedido, Turno, Vehiculo, normalizar_telefono

PATRON_CODIGO = re.compile(r"TLR-?([A-HJ-NP-Z2-9]{8})", re.I)
PATRON_PEDIDO = re.compile(r"PED-?([A-HJ-NP-Z2-9]{8})", re.I)
PATRON_SOLO_CODIGO = re.compile(r"^([A-HJ-NP-Z2-9]{8})$", re.I)
PATRON_TURNO = re.compile(r"turno\s+(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\s+(\d{1,2}):(\d{2})\s*(.*)", re.I | re.S)


def _sin_tildes(texto):
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn").lower().strip()


def menu():
    return (
        f"Hola, soy el asistente de {settings.TALLER_NOMBRE}. Respondé con un número:\n"
        "1 - Estado de mi reparación\n"
        "2 - Horarios y ubicación\n"
        "3 - Pedir un turno\n"
        "4 - Hablar con una persona\n\n"
        "También podés enviarme directo tu código de seguimiento (por ejemplo TLR-AB12CD34) "
        "o el de un pedido de la tienda (por ejemplo PED-AB12CD34)."
    )


def buscar_cliente(telefono):
    tel = normalizar_telefono(telefono)
    if not tel:
        return None
    cliente = Cliente.objects.filter(telefono=tel).first()
    if not cliente and len(tel) >= 8:
        # WhatsApp y la agenda a veces difieren en el prefijo (por ejemplo, un 9 de más): se compara el final
        cliente = Cliente.objects.filter(telefono__endswith=tel[-8:]).first()
    return cliente


def texto_estado(orden):
    v = orden.vehiculo
    partes = [f"{v.marca} {v.modelo} ({orden.codigo}): {orden.get_estado_display()}."]
    if orden.presupuesto_estado == Orden.Presupuesto.PENDIENTE:
        partes.append(f"Tenés un presupuesto de ${orden.total:,.2f} esperando tu respuesta.")
    if orden.fecha_estimada and orden.estado != Orden.Estado.FINALIZADO:
        partes.append(f"Entrega estimada: {orden.fecha_estimada:%d/%m/%Y}.")
    ultimo = orden.cambios.exclude(comentario="").last()
    if ultimo:
        partes.append(ultimo.comentario)
    partes.append(f"Detalle: {orden.url_publica}")
    return "\n".join(partes)


def texto_pedido(pedido):
    partes = [f"Pedido {pedido.codigo}: {pedido.estado_texto}.", f"Total: ${pedido.total:,.2f}."]
    if pedido.estado == Pedido.Estado.PENDIENTE and pedido.metodo_pago == Pedido.Metodo.TRANSFERENCIA:
        partes.append("Falta la transferencia para confirmarlo.")
    partes.append(f"Detalle: {pedido.url_publica}")
    return "\n".join(partes)


def _responder_estado(telefono):
    cliente = buscar_cliente(telefono)
    if cliente:
        ordenes = Orden.objects.filter(vehiculo__cliente=cliente).exclude(estado=Orden.Estado.FINALIZADO)
        if ordenes.exists():
            return "\n\n".join(texto_estado(o) for o in ordenes[:3])
        return "No tenés reparaciones en curso. Si querés consultar una anterior, enviame su código de seguimiento."
    return "Enviame tu código de seguimiento (está en el comprobante de ingreso, por ejemplo TLR-AB12CD34)."


def _responder_turno(telefono, texto):
    cliente = buscar_cliente(telefono)
    m = PATRON_TURNO.match(texto.strip())
    if not m:
        proximos = []
        hoy = timezone.localdate()
        for i in range(1, 15):
            dia = hoy + timedelta(days=i)
            if dia.weekday() not in settings.DIAS_ATENCION:
                continue
            ocupados = Turno.objects.filter(estado__in=Turno.ACTIVOS, fecha_hora__date=dia).count()
            if ocupados < settings.MAX_TURNOS_DIA:
                proximos.append(f"{dia:%d/%m} ({settings.MAX_TURNOS_DIA - ocupados} lugares)")
            if len(proximos) == 5:
                break
        libres = ", ".join(proximos) if proximos else "consultanos por teléfono"
        return (f"Días con lugar: {libres}.\nPara pedir turno escribí:\nTURNO día/mes hora:minutos motivo\n"
                f"Ejemplo: TURNO 15/03 09:30 cambio de aceite\nAtendemos de {settings.HORA_APERTURA} a {settings.HORA_CIERRE} h.")
    if not cliente:
        return "No encuentro tu número en nuestros registros. Llamanos para registrarte y después pedí tu turno por acá."
    dia, mes, anio, hora, minuto, motivo = m.groups()
    ahora = timezone.localtime()
    try:
        anio = int(anio) if anio else ahora.year
        anio = anio + 2000 if anio < 100 else anio
        fecha = timezone.make_aware(datetime(anio, int(mes), int(dia), int(hora), int(minuto)))
        if not m.group(3) and fecha < ahora:
            fecha = fecha.replace(year=fecha.year + 1)
    except ValueError:
        return "No pude entender la fecha. Probá con este formato: TURNO 15/03 09:30 cambio de aceite"
    vehiculos = list(cliente.vehiculos.all())
    if not vehiculos:
        return "No tenés vehículos registrados. Llamanos para cargarlo y pedir tu turno."
    vehiculo = vehiculos[0] if len(vehiculos) == 1 else next((v for v in vehiculos if v.patente in motivo.upper().replace(" ", "")), None)
    if vehiculo is None:
        patentes = ", ".join(v.patente for v in vehiculos)
        return f"Tenés varios vehículos registrados ({patentes}). Agregá la patente al final del mensaje."
    turno = Turno(vehiculo=vehiculo, fecha_hora=fecha, motivo=(motivo.strip() or "Consulta general")[:200], origen="whatsapp")
    try:
        turno.full_clean()
    except Exception as e:  # ValidationError
        mensajes = getattr(e, "messages", [str(e)])
        return "No pude reservar ese turno: " + " ".join(mensajes)
    turno.save()
    return (f"Listo, pedimos tu turno para el {timezone.localtime(turno.fecha_hora):%d/%m/%Y a las %H:%M} "
            f"({vehiculo.patente}). Queda pendiente hasta que el taller lo confirme.")


def responder(telefono, texto):
    """Devuelve el texto con el que el bot contesta a `texto` enviado desde `telefono`."""
    original = (texto or "").strip()
    if not original:
        return menu()
    p = PATRON_PEDIDO.search(original)
    if p:
        pedido = Pedido.objects.filter(codigo="PED-" + p.group(1).upper()).first()
        return texto_pedido(pedido) if pedido else "No encontré ningún pedido con ese código. Revisá que esté bien escrito."
    m = PATRON_CODIGO.search(original) or PATRON_SOLO_CODIGO.match(original)
    if m:
        orden = Orden.objects.filter(codigo="TLR-" + m.group(1).upper()).select_related("vehiculo").first()
        return texto_estado(orden) if orden else "No encontré ninguna reparación con ese código. Revisá que esté bien escrito."
    t = _sin_tildes(original)
    if t.startswith("turno") or t == "3":
        return _responder_turno(telefono, original)
    if t in ("1", "estado", "mi auto", "seguimiento", "mi reparacion"):
        return _responder_estado(telefono)
    if t in ("2", "horario", "horarios", "ubicacion", "direccion", "donde estan"):
        lineas = [f"Horarios: {settings.TALLER_HORARIOS}"]
        if settings.TALLER_DIRECCION:
            lineas.append(f"Dirección: {settings.TALLER_DIRECCION}")
        if settings.TALLER_TELEFONO:
            lineas.append(f"Teléfono: {settings.TALLER_TELEFONO}")
        return "\n".join(lineas)
    if t in ("4", "persona", "humano", "asesor", "hablar"):
        tel = f" al {settings.TALLER_TELEFONO}" if settings.TALLER_TELEFONO else ""
        return f"Avisamos al equipo. Si es urgente, llamanos{tel}. Te respondemos apenas podamos."
    return menu()
