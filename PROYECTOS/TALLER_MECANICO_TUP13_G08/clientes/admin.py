from django.contrib import admin

from .models import Cliente, Vehiculo


class VehiculoInline(admin.TabularInline):
    model = Vehiculo
    extra = 0


@admin.register(Cliente)
class ClienteAdmin(admin.ModelAdmin):
    list_display = ("nombre", "dni")
    search_fields = ("nombre", "dni")
    inlines = [VehiculoInline]


@admin.register(Vehiculo)
class VehiculoAdmin(admin.ModelAdmin):
    list_display = ("patente", "marca", "anio", "cliente")
    search_fields = ("patente", "marca", "cliente__nombre")