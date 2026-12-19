from io import BytesIO

import qrcode
import qrcode.image.svg
from django.core.cache import cache


def limitar(request, clave, maximo=20, ventana=60):
    """Limita pedidos por IP. Devuelve False si se superó el máximo en la ventana (segundos).
    Detrás de un proxy, configurá el proxy para que REMOTE_ADDR sea la IP real del visitante."""
    ip = request.META.get("REMOTE_ADDR", "?")
    k = f"limite:{clave}:{ip}"
    cache.add(k, 0, ventana)
    try:
        n = cache.incr(k)
    except ValueError:
        cache.set(k, 1, ventana)
        n = 1
    return n <= maximo


def qr_svg(texto):
    """Código QR como SVG en línea (no necesita Pillow)."""
    imagen = qrcode.make(texto, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    buf = BytesIO()
    imagen.save(buf)
    return buf.getvalue().decode().split("?>", 1)[-1]
