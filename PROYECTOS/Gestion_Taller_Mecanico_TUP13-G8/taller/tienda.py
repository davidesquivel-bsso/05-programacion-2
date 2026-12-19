"""Carrito (guardado en la sesión del visitante) y creación de pedidos de la tienda.

El carrito solo guarda «id de producto -> cantidad». Los precios y el stock se leen siempre de la base de datos,
nunca del navegador del cliente."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F

from .models import ItemPedido, Pedido, Repuesto

MAX_POR_PRODUCTO = 99


class Carrito:
    CLAVE = "carrito"

    def __init__(self, session):
        self.session = session
        self.items = {}
        for k, v in (session.get(self.CLAVE) or {}).items():
            try:
                pk, cantidad = int(k), int(v)
            except (TypeError, ValueError):
                continue
            if cantidad > 0:
                self.items[pk] = min(cantidad, MAX_POR_PRODUCTO)

    def _guardar(self):
        self.session[self.CLAVE] = {str(k): v for k, v in self.items.items()}
        self.session.modified = True

    def agregar(self, pk, cantidad=1):
        self.items[pk] = min(self.items.get(pk, 0) + cantidad, MAX_POR_PRODUCTO)
        self._guardar()

    def fijar(self, pk, cantidad):
        if cantidad <= 0:
            self.items.pop(pk, None)
        else:
            self.items[pk] = min(cantidad, MAX_POR_PRODUCTO)
        self._guardar()

    def vaciar(self):
        self.items = {}
        self._guardar()

    @property
    def unidades(self):
        return sum(self.items.values())

    def lineas(self):
        """Productos del carrito con su precio y disponibilidad actuales."""
        productos = Repuesto.objects.filter(pk__in=self.items, en_tienda=True).in_bulk()
        lineas = []
        for pk, cantidad in self.items.items():
            producto = productos.get(pk)
            if producto is None:
                continue  # lo sacaron de la tienda: no se muestra ni se cobra
            disponible = max(producto.stock, 0)
            lineas.append({"producto": producto, "cantidad": cantidad, "subtotal": producto.precio_venta * cantidad,
                           "disponible": disponible, "alcanza": cantidad <= disponible})
        return lineas

    def subtotal(self, lineas=None):
        return sum(((l["subtotal"] for l in (self.lineas() if lineas is None else lineas))), 0)


@transaction.atomic
def crear_pedido(carrito, datos):
    """Crea el pedido y descuenta el stock en una sola transacción. Lanza ValidationError si algo no alcanza."""
    if not carrito.items:
        raise ValidationError("Tu carrito está vacío.")
    productos = Repuesto.objects.filter(pk__in=carrito.items, en_tienda=True).in_bulk()
    errores = []
    for pk, cantidad in carrito.items.items():
        producto = productos.get(pk)
        if producto is None:
            errores.append("Un producto de tu carrito ya no está disponible.")
        elif producto.stock < cantidad:
            errores.append(f"«{producto.nombre}»: quedan {max(producto.stock, 0)} unidades y pediste {cantidad}.")
    if errores:
        raise ValidationError(errores)

    envio = settings.TIENDA_COSTO_ENVIO if datos["entrega"] == Pedido.Entrega.ENVIO else 0
    pedido = Pedido.objects.create(costo_envio=envio, **datos)
    for pk, cantidad in sorted(carrito.items.items()):
        producto = productos[pk]
        # El filtro por stock hace de candado: si otro cliente compró lo mismo un instante antes, no se descuenta de más
        descontados = Repuesto.objects.filter(pk=pk, stock__gte=cantidad).update(stock=F("stock") - cantidad)
        if not descontados:
            raise ValidationError(f"«{producto.nombre}» se agotó mientras comprabas. Revisá tu carrito.")
        ItemPedido.objects.create(pedido=pedido, repuesto=producto, descripcion=producto.nombre,
                                  cantidad=cantidad, precio_unitario=producto.precio_venta)
    return pedido


def vencer_pedidos(dias):
    """Cancela (y devuelve el stock de) los pedidos sin pagar con más de `dias` días. Devuelve cuántos canceló."""
    from datetime import timedelta
    from django.utils import timezone

    limite = timezone.now() - timedelta(days=dias)
    cancelados = 0
    for pedido in Pedido.objects.filter(estado=Pedido.Estado.PENDIENTE, creado__lt=limite):
        pedido.cambiar_estado(Pedido.Estado.CANCELADO)
        cancelados += 1
    return cancelados
