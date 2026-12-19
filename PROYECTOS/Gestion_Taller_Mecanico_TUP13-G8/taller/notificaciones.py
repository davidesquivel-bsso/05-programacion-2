"""Avisos automáticos al cliente. Nunca rompen el flujo principal si el envío falla."""
import logging

from django.conf import settings

from .models import Orden
from .whatsapp import enviar_texto

logger = logging.getLogger(__name__)


def _enviar(orden, texto):
    cliente = orden.vehiculo.cliente
    if not cliente.acepta_whatsapp or not cliente.telefono:
        return False
    try:
        return enviar_texto(cliente.telefono, texto)
    except Exception:  # pragma: no cover
        logger.exception("Falló la notificación de la orden %s", orden.codigo)
        return False


def notificar_estado(orden, cambio):
    v = orden.vehiculo
    if cambio.estado == Orden.Estado.FINALIZADO:
        cuerpo = f"Tu {v.marca} {v.modelo} ya está listo para retirar."
    else:
        cuerpo = f"Tu {v.marca} {v.modelo} pasó a: {cambio.get_estado_display()}."
    if cambio.comentario:
        cuerpo += f"\n{cambio.comentario}"
    texto = (f"Hola {orden.vehiculo.cliente.nombre}, te escribe {settings.TALLER_NOMBRE}.\n{cuerpo}\n"
             f"Seguí tu reparación: {orden.url_publica}")
    return _enviar(orden, texto)


def notificar_presupuesto(orden):
    texto = (f"Hola {orden.vehiculo.cliente.nombre}, ya tenemos el presupuesto de tu {orden.vehiculo.marca} "
             f"{orden.vehiculo.modelo}: total ${orden.total:,.2f}.\n"
             f"Podés verlo y aprobarlo acá: {orden.url_publica}")
    return _enviar(orden, texto)


def notificar_turno(turno):
    from django.utils import timezone
    cliente = turno.vehiculo.cliente
    if not cliente.acepta_whatsapp or not cliente.telefono:
        return False
    texto = (f"Hola {cliente.nombre}, tu turno en {settings.TALLER_NOMBRE} quedó {turno.get_estado_display().lower()} "
             f"para el {timezone.localtime(turno.fecha_hora):%d/%m/%Y a las %H:%M}.")
    try:
        return enviar_texto(cliente.telefono, texto)
    except Exception:  # pragma: no cover
        return False


def notificar_pedido(pedido):
    """Aviso por WhatsApp al comprador de la tienda, según el estado del pedido."""
    from .models import Pedido
    if not pedido.avisar_whatsapp or not pedido.telefono:
        return False
    E = Pedido.Estado
    if pedido.estado == E.PENDIENTE:
        pago = ("Para confirmarlo, transferí el total y avisanos." if pedido.metodo_pago == Pedido.Metodo.TRANSFERENCIA
                else "Lo pagás al retirar.")
        cuerpo = f"recibimos tu pedido {pedido.codigo} por ${pedido.total:,.2f}. {pago}"
    elif pedido.estado == E.PAGADO:
        cuerpo = f"confirmamos el pago de tu pedido {pedido.codigo}. Lo estamos preparando."
    elif pedido.estado == E.LISTO:
        cuerpo = (f"tu pedido {pedido.codigo} ya está listo para retirar." if pedido.entrega == Pedido.Entrega.RETIRO
                  else f"tu pedido {pedido.codigo} salió para tu domicilio.")
    elif pedido.estado == E.CANCELADO:
        cuerpo = f"tu pedido {pedido.codigo} fue cancelado. Si tenés dudas, escribinos."
    else:
        return False
    texto = f"Hola {pedido.nombre}, te escribe {settings.TALLER_NOMBRE}: {cuerpo}\nSeguilo acá: {pedido.url_publica}"
    try:
        return enviar_texto(pedido.telefono, texto)
    except Exception:  # pragma: no cover
        logger.exception("Falló la notificación del pedido %s", pedido.codigo)
        return False
