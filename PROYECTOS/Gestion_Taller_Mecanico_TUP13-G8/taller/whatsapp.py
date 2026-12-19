"""Envío y validación de mensajes con la WhatsApp Cloud API de Meta."""
import hashlib
import hmac
import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)


def enviar_texto(telefono, texto):
    """Envía un mensaje de texto. Sin credenciales configuradas, solo lo registra (modo simulado)."""
    if not (settings.WHATSAPP_TOKEN and settings.WHATSAPP_PHONE_ID):
        logger.info("[WhatsApp simulado] a %s: %s", telefono, texto)
        return False
    url = f"https://graph.facebook.com/{settings.WHATSAPP_API_VERSION}/{settings.WHATSAPP_PHONE_ID}/messages"
    try:
        r = requests.post(
            url,
            headers={"Authorization": f"Bearer {settings.WHATSAPP_TOKEN}"},
            json={"messaging_product": "whatsapp", "to": telefono, "type": "text", "text": {"body": texto[:4000]}},
            timeout=10,
        )
        r.raise_for_status()
        return True
    except requests.RequestException:
        logger.exception("No se pudo enviar el WhatsApp a %s", telefono)
        return False


def firma_valida(cuerpo, cabecera):
    """Verifica la firma X-Hub-Signature-256 que Meta agrega a cada webhook."""
    secreto = settings.WHATSAPP_APP_SECRET
    if not secreto:
        return settings.DEBUG  # sin secreto solo se acepta en desarrollo
    esperado = "sha256=" + hmac.new(secreto.encode(), cuerpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, cabecera or "")
