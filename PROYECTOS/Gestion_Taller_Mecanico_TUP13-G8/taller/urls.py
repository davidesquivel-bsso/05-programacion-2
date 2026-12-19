from django.contrib.auth import views as auth_views
from django.urls import path

from . import views as v
from . import views_sitio as w
from . import views_tienda as t

urlpatterns = [
    # Sitio público
    path("", w.inicio, name="inicio"),
    path("nosotros/", w.nosotros, name="nosotros"),
    path("servicios/", w.servicios, name="servicios"),
    path("servicios/<slug:slug>/", w.servicio_detalle, name="servicio_detalle"),
    path("contacto/", w.contacto, name="contacto"),
    path("turno/", w.pedir_turno, name="pedir_turno"),

    # Tienda pública
    path("tienda/", t.tienda, name="tienda"),
    path("tienda/producto/<int:pk>/", t.producto, name="tienda_producto"),
    path("tienda/carrito/", t.carrito, name="carrito"),
    path("tienda/carrito/agregar/<int:pk>/", t.carrito_agregar, name="carrito_agregar"),
    path("tienda/finalizar/", t.checkout, name="checkout"),
    path("tienda/pedido/<str:codigo>/", t.pedido_detalle, name="pedido_detalle"),

    # Panel interno
    path("panel/", v.dashboard, name="dashboard"),
    path("panel/pedidos/", t.pedido_lista, name="pedido_lista"),
    path("panel/pedidos/<int:pk>/", t.pedido_panel, name="pedido_panel"),
    path("panel/pedidos/<int:pk>/accion/", t.pedido_accion, name="pedido_accion"),
    path("panel/solicitudes/", v.solicitud_lista, name="solicitud_lista"),
    path("panel/solicitudes/<int:pk>/accion/", v.solicitud_accion, name="solicitud_accion"),
    path("login/", auth_views.LoginView.as_view(template_name="login.html", redirect_authenticated_user=True), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),

    path("panel/clientes/", v.cliente_lista, name="cliente_lista"),
    path("panel/clientes/nuevo/", v.cliente_crear, name="cliente_crear"),
    path("panel/clientes/<int:pk>/", v.cliente_detalle, name="cliente_detalle"),
    path("panel/clientes/<int:pk>/editar/", v.cliente_editar, name="cliente_editar"),

    path("panel/vehiculos/", v.vehiculo_lista, name="vehiculo_lista"),
    path("panel/vehiculos/nuevo/", v.vehiculo_crear, name="vehiculo_crear"),
    path("panel/vehiculos/<int:pk>/", v.vehiculo_detalle, name="vehiculo_detalle"),
    path("panel/vehiculos/<int:pk>/editar/", v.vehiculo_editar, name="vehiculo_editar"),

    path("panel/servicios/", v.servicio_lista, name="servicio_lista"),
    path("panel/servicios/nuevo/", v.servicio_crear, name="servicio_crear"),
    path("panel/servicios/<int:pk>/editar/", v.servicio_editar, name="servicio_editar"),

    path("panel/repuestos/", v.repuesto_lista, name="repuesto_lista"),
    path("panel/repuestos/nuevo/", v.repuesto_crear, name="repuesto_crear"),
    path("panel/repuestos/<int:pk>/editar/", v.repuesto_editar, name="repuesto_editar"),

    path("panel/ordenes/", v.orden_lista, name="orden_lista"),
    path("panel/ordenes/nueva/", v.orden_crear, name="orden_crear"),
    path("panel/ordenes/<int:pk>/", v.orden_detalle, name="orden_detalle"),
    path("panel/ordenes/<int:pk>/editar/", v.orden_editar, name="orden_editar"),
    path("panel/ordenes/<int:pk>/items/agregar/", v.orden_item_agregar, name="orden_item_agregar"),
    path("panel/ordenes/<int:pk>/items/<int:item_pk>/quitar/", v.orden_item_quitar, name="orden_item_quitar"),
    path("panel/ordenes/<int:pk>/estado/", v.orden_estado, name="orden_estado"),
    path("panel/ordenes/<int:pk>/presupuesto/", v.orden_presupuesto, name="orden_presupuesto"),
    path("panel/ordenes/<int:pk>/pagos/agregar/", v.orden_pago_agregar, name="orden_pago_agregar"),
    path("panel/ordenes/<int:pk>/imprimir/", v.orden_imprimir, name="orden_imprimir"),

    path("panel/turnos/", v.turno_lista, name="turno_lista"),
    path("panel/turnos/nuevo/", v.turno_crear, name="turno_crear"),
    path("panel/turnos/<int:pk>/editar/", v.turno_editar, name="turno_editar"),
    path("panel/turnos/<int:pk>/accion/", v.turno_accion, name="turno_accion"),

    # Públicas (sin login)
    path("seguimiento/", v.seguimiento_buscar, name="seguimiento_buscar"),
    path("seguimiento/<str:codigo>/", v.seguimiento_detalle, name="seguimiento_detalle"),
    path("seguimiento/<str:codigo>/presupuesto/", v.seguimiento_presupuesto, name="seguimiento_presupuesto"),
    path("whatsapp/webhook/", v.whatsapp_webhook, name="whatsapp_webhook"),
]
