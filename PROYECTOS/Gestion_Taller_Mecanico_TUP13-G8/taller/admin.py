from django.contrib import admin

from .models import (CambioEstado, Cliente, ItemOrden, ItemPedido, Orden, Pago, Pedido, Repuesto, Servicio, Solicitud, Turno,
                     Vehiculo)


class ItemInline(admin.TabularInline):
    model = ItemOrden
    extra = 0


class PagoInline(admin.TabularInline):
    model = Pago
    extra = 0


@admin.register(Orden)
class OrdenAdmin(admin.ModelAdmin):
    list_display = ("codigo", "vehiculo", "estado", "presupuesto_estado", "fecha_ingreso")
    list_filter = ("estado", "presupuesto_estado")
    search_fields = ("codigo", "vehiculo__patente")
    readonly_fields = ("codigo", "stock_descontado")
    inlines = [ItemInline, PagoInline]


@admin.register(Cliente)
class ClienteAdmin(admin.ModelAdmin):
    list_display = ("apellido", "nombre", "telefono")
    search_fields = ("apellido", "nombre", "telefono")


@admin.register(Vehiculo)
class VehiculoAdmin(admin.ModelAdmin):
    list_display = ("patente", "marca", "modelo", "cliente")
    search_fields = ("patente", "marca", "modelo")


class ItemPedidoInline(admin.TabularInline):
    model = ItemPedido
    extra = 0
    readonly_fields = ("repuesto", "descripcion", "cantidad", "precio_unitario")
    can_delete = False


@admin.register(Pedido)
class PedidoAdmin(admin.ModelAdmin):
    list_display = ("codigo", "nombre", "entrega", "metodo_pago", "estado", "creado")
    list_filter = ("estado", "entrega", "metodo_pago")
    search_fields = ("codigo", "nombre", "telefono")
    readonly_fields = ("codigo", "pagado_en")
    inlines = [ItemPedidoInline]


@admin.register(Repuesto)
class RepuestoAdmin(admin.ModelAdmin):
    list_display = ("codigo", "nombre", "stock", "precio_venta", "en_tienda", "categoria")
    list_filter = ("en_tienda", "categoria")
    search_fields = ("codigo", "nombre")


admin.site.register([Servicio, Turno, CambioEstado, Solicitud])
