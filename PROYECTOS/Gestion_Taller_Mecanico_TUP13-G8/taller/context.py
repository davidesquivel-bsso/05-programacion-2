from django.conf import settings

from .models import Pedido, Solicitud
from .sitio import SERVICIOS
from .tienda import Carrito
from .views import es_gestion


def negocio(request):
    gestion = es_gestion(request.user) if hasattr(request, "user") else False
    return {
        "TALLER_NOMBRE": settings.TALLER_NOMBRE,
        "TALLER_TELEFONO": settings.TALLER_TELEFONO,
        "TALLER_DIRECCION": settings.TALLER_DIRECCION,
        "TALLER_HORARIOS": settings.TALLER_HORARIOS,
        "TALLER_EMAIL": settings.TALLER_EMAIL,
        "TALLER_WHATSAPP": settings.TALLER_WHATSAPP,
        "TALLER_MAPA_URL": settings.TALLER_MAPA_URL,
        "SERVICIOS_MENU": SERVICIOS,
        "es_gestion": gestion,
        "solicitudes_nuevas": Solicitud.objects.filter(estado=Solicitud.Estado.NUEVA).count() if gestion else 0,
        "TIENDA_ACTIVA": settings.TIENDA_ACTIVA,
        "carrito_unidades": Carrito(request.session).unidades if hasattr(request, "session") else 0,
        "pedidos_activos": Pedido.objects.filter(estado__in=(Pedido.Estado.PENDIENTE, Pedido.Estado.PAGADO)).count() if gestion else 0,
    }
