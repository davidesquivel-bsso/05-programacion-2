import secrets
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import F
from django.urls import reverse
from django.utils import timezone

# Sin I, O, 0 y 1 para evitar confusiones al dictar o tipear el código
ALFABETO = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def generar_codigo():
    """Código público de seguimiento. No es secuencial, así que no se puede adivinar."""
    while True:
        codigo = "TLR-" + "".join(secrets.choice(ALFABETO) for _ in range(8))
        if not Orden.objects.filter(codigo=codigo).exists():
            return codigo


def normalizar_telefono(valor):
    return "".join(c for c in (valor or "") if c.isdigit())


class Cliente(models.Model):
    nombre = models.CharField(max_length=80)
    apellido = models.CharField(max_length=80)
    telefono = models.CharField(
        max_length=20, help_text="Con código de país, sin + ni espacios. Se usa para el bot de WhatsApp."
    )
    email = models.EmailField(blank=True)
    documento = models.CharField("DNI / documento", max_length=20, blank=True)
    direccion = models.CharField("dirección", max_length=150, blank=True)
    acepta_whatsapp = models.BooleanField(
        "acepta avisos por WhatsApp", default=True,
        help_text="Si se desmarca, no se le envían notificaciones automáticas.",
    )
    notas = models.TextField(blank=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["apellido", "nombre"]

    def save(self, *args, **kwargs):
        self.telefono = normalizar_telefono(self.telefono)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.apellido}, {self.nombre}"

    @property
    def nombre_completo(self):
        return f"{self.nombre} {self.apellido}"

    def get_absolute_url(self):
        return reverse("cliente_detalle", args=[self.pk])


class Vehiculo(models.Model):
    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name="vehiculos")
    patente = models.CharField(max_length=12, unique=True)
    marca = models.CharField(max_length=60)
    modelo = models.CharField(max_length=60)
    anio = models.PositiveSmallIntegerField("año", null=True, blank=True)
    color = models.CharField(max_length=40, blank=True)
    kilometraje = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["patente"]

    def save(self, *args, **kwargs):
        self.patente = "".join(self.patente.split()).upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.marca} {self.modelo} ({self.patente})"

    def get_absolute_url(self):
        return reverse("vehiculo_detalle", args=[self.pk])


class Servicio(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    descripcion = models.TextField(blank=True)
    precio_base = models.DecimalField("precio base", max_digits=10, decimal_places=2, default=0)
    horas_estimadas = models.DecimalField("horas estimadas", max_digits=4, decimal_places=1, default=1)
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre

    def get_absolute_url(self):
        return reverse("servicio_lista")


class Repuesto(models.Model):
    codigo = models.CharField("código", max_length=40, unique=True)
    nombre = models.CharField(max_length=120)
    proveedor = models.CharField(max_length=120, blank=True)
    stock = models.IntegerField(default=0)
    stock_minimo = models.PositiveIntegerField("stock mínimo", default=2)
    precio_costo = models.DecimalField("precio de costo", max_digits=10, decimal_places=2, default=0)
    precio_venta = models.DecimalField("precio de venta", max_digits=10, decimal_places=2, default=0)

    class Categoria(models.TextChoices):
        REPUESTOS = "repuestos", "Repuestos"
        CUBIERTAS = "cubiertas", "Cubiertas y llantas"
        ACEITES = "aceites", "Aceites y lubricantes"
        FILTROS = "filtros", "Filtros"
        BATERIAS = "baterias", "Baterías"
        ACCESORIOS = "accesorios", "Accesorios"
        HERRAMIENTAS = "herramientas", "Herramientas"
        OTROS = "otros", "Otros"

    # Datos de la tienda online: el stock es el mismo que usan las reparaciones
    en_tienda = models.BooleanField("publicar en la tienda", default=False)
    categoria = models.CharField("categoría", max_length=15, choices=Categoria.choices, default=Categoria.REPUESTOS)
    descripcion = models.TextField("descripción para la tienda", blank=True)
    imagen = models.ImageField("foto", upload_to="productos/", blank=True)

    class Meta:
        ordering = ["nombre"]

    def __str__(self):
        return f"{self.nombre} ({self.codigo})"

    def clean(self):
        if self.en_tienda and (self.precio_venta or 0) <= 0:
            raise ValidationError({"precio_venta": "Para publicarlo en la tienda tiene que tener precio de venta."})

    @property
    def bajo_stock(self):
        return self.stock <= self.stock_minimo

    def get_absolute_url(self):
        return reverse("repuesto_lista")


class Orden(models.Model):
    class Estado(models.TextChoices):
        DIAGNOSTICO = "diagnostico", "Diagnóstico"
        REPUESTOS = "repuestos", "Búsqueda de repuestos"
        REPARACION = "reparacion", "En reparación"
        FINALIZADO = "finalizado", "Finalizado"

    class Presupuesto(models.TextChoices):
        NINGUNO = "ninguno", "Sin presupuesto"
        PENDIENTE = "pendiente", "Esperando respuesta del cliente"
        APROBADO = "aprobado", "Aprobado"
        RECHAZADO = "rechazado", "Rechazado"

    codigo = models.CharField(max_length=12, unique=True, default=generar_codigo, editable=False)
    vehiculo = models.ForeignKey(Vehiculo, on_delete=models.PROTECT, related_name="ordenes")
    mecanico = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="ordenes"
    )
    estado = models.CharField(max_length=20, choices=Estado.choices, default=Estado.DIAGNOSTICO)
    problema = models.TextField("problema informado")
    kilometraje_ingreso = models.PositiveIntegerField("kilometraje al ingreso", default=0)
    fecha_ingreso = models.DateTimeField(auto_now_add=True)
    fecha_estimada = models.DateField("fecha estimada de entrega", null=True, blank=True)
    fecha_finalizacion = models.DateTimeField(null=True, blank=True, editable=False)
    observaciones_internas = models.TextField(
        "observaciones internas", blank=True, help_text="Solo las ve el personal. No aparecen en el seguimiento público."
    )

    presupuesto_estado = models.CharField(
        max_length=12, choices=Presupuesto.choices, default=Presupuesto.NINGUNO, editable=False
    )
    presupuesto_notas = models.TextField("notas del presupuesto", blank=True)
    presupuesto_validez_dias = models.PositiveSmallIntegerField("validez (días)", default=7)
    presupuesto_enviado = models.DateTimeField(null=True, blank=True, editable=False)
    presupuesto_respondido = models.DateTimeField(null=True, blank=True, editable=False)
    stock_descontado = models.BooleanField(default=False, editable=False)

    class Meta:
        ordering = ["-fecha_ingreso"]
        verbose_name = "orden de reparación"
        verbose_name_plural = "órdenes de reparación"

    def __str__(self):
        return f"{self.codigo} - {self.vehiculo}"

    def get_absolute_url(self):
        return reverse("orden_detalle", args=[self.pk])

    @property
    def url_publica(self):
        return settings.SITE_URL + reverse("seguimiento_detalle", args=[self.codigo])

    def save(self, *args, **kwargs):
        nueva = self._state.adding
        super().save(*args, **kwargs)
        if nueva:
            CambioEstado.objects.create(orden=self, estado=self.estado, comentario="Vehículo recibido en el taller.")
            if self.kilometraje_ingreso > self.vehiculo.kilometraje:
                Vehiculo.objects.filter(pk=self.vehiculo_id).update(kilometraje=self.kilometraje_ingreso)

    # ---- importes ----
    @property
    def total(self):
        return sum((i.subtotal for i in self.items.all()), Decimal("0.00"))

    @property
    def total_pagado(self):
        return sum((p.monto for p in self.pagos.all()), Decimal("0.00"))

    @property
    def saldo(self):
        return self.total - self.total_pagado

    # ---- estados ----
    def fases(self, cambios=None):
        """Las 4 fases con su situación (hecha / actual / pendiente) y la fecha en que se alcanzó."""
        cambios = list(cambios if cambios is not None else self.cambios.all())
        valores = self.Estado.values
        actual = valores.index(self.estado)
        resultado = []
        for i, (valor, etiqueta) in enumerate(self.Estado.choices):
            fechas = [c.fecha for c in cambios if c.estado == valor]
            if i < actual:
                situacion = "hecha"
            elif i == actual:
                situacion = "final" if self.estado == self.Estado.FINALIZADO else "actual"
            else:
                situacion = "pendiente"
            resultado.append({"valor": valor, "etiqueta": etiqueta, "situacion": situacion,
                              "fecha": fechas[-1] if fechas and i <= actual else None, "numero": i + 1})
        return resultado

    @property
    def siguiente_estado(self):
        valores = self.Estado.values
        i = valores.index(self.estado)
        return valores[i + 1] if i + 1 < len(valores) else None

    def cambiar_estado(self, nuevo, usuario=None, comentario=""):
        if nuevo not in self.Estado.values:
            raise ValidationError("El estado indicado no existe.")
        if nuevo == self.estado:
            raise ValidationError("La orden ya está en ese estado.")
        avanza_a_trabajo = nuevo in (self.Estado.REPARACION, self.Estado.FINALIZADO)
        if avanza_a_trabajo and self.presupuesto_estado in (self.Presupuesto.PENDIENTE, self.Presupuesto.RECHAZADO):
            raise ValidationError("No se puede avanzar: el presupuesto todavía no fue aprobado por el cliente.")
        with transaction.atomic():
            if avanza_a_trabajo and not self.stock_descontado:
                for item in self.items.filter(repuesto__isnull=False):
                    item.descontar()
                self.stock_descontado = True
            self.estado = nuevo
            self.fecha_finalizacion = timezone.now() if nuevo == self.Estado.FINALIZADO else None
            self.save()
            return CambioEstado.objects.create(orden=self, estado=nuevo, comentario=comentario, usuario=usuario)

    # ---- ítems ----
    def _validar_editable(self):
        if self.estado == self.Estado.FINALIZADO:
            raise ValidationError("La orden está finalizada: ya no se pueden modificar los ítems.")

    def _invalidar_presupuesto(self):
        if self.presupuesto_estado in (self.Presupuesto.PENDIENTE, self.Presupuesto.APROBADO):
            self.presupuesto_estado = self.Presupuesto.NINGUNO
            self.presupuesto_respondido = None
            self.save(update_fields=["presupuesto_estado", "presupuesto_respondido"])
            return True
        return False

    def agregar_item(self, item):
        """Devuelve True si el cambio obligó a volver a enviar el presupuesto."""
        self._validar_editable()
        with transaction.atomic():
            item.orden = self
            item.save()
            if item.repuesto_id and self.stock_descontado:
                item.descontar()
            return self._invalidar_presupuesto()

    def quitar_item(self, item):
        self._validar_editable()
        with transaction.atomic():
            if item.repuesto_id and self.stock_descontado:
                item.devolver()
            item.delete()
            return self._invalidar_presupuesto()

    # ---- presupuesto ----
    def enviar_presupuesto(self):
        self._validar_editable()
        if not self.items.exists():
            raise ValidationError("Agregá al menos un ítem antes de enviar el presupuesto.")
        self.presupuesto_estado = self.Presupuesto.PENDIENTE
        self.presupuesto_enviado = timezone.now()
        self.presupuesto_respondido = None
        self.save(update_fields=["presupuesto_estado", "presupuesto_enviado", "presupuesto_respondido", "presupuesto_notas",
                                 "presupuesto_validez_dias"])

    def responder_presupuesto(self, aprobado):
        if self.presupuesto_estado != self.Presupuesto.PENDIENTE:
            raise ValidationError("El presupuesto no está esperando una respuesta.")
        self.presupuesto_estado = self.Presupuesto.APROBADO if aprobado else self.Presupuesto.RECHAZADO
        self.presupuesto_respondido = timezone.now()
        self.save(update_fields=["presupuesto_estado", "presupuesto_respondido"])

    def reabrir_presupuesto(self):
        self.presupuesto_estado = self.Presupuesto.NINGUNO
        self.presupuesto_respondido = None
        self.save(update_fields=["presupuesto_estado", "presupuesto_respondido"])


class ItemOrden(models.Model):
    class Tipo(models.TextChoices):
        SERVICIO = "servicio", "Servicio del catálogo"
        REPUESTO = "repuesto", "Repuesto"
        OTRO = "otro", "Mano de obra u otro concepto"

    orden = models.ForeignKey(Orden, on_delete=models.CASCADE, related_name="items")
    tipo = models.CharField(max_length=10, choices=Tipo.choices, default=Tipo.SERVICIO)
    servicio = models.ForeignKey(Servicio, null=True, blank=True, on_delete=models.PROTECT)
    repuesto = models.ForeignKey(Repuesto, null=True, blank=True, on_delete=models.PROTECT)
    descripcion = models.CharField("descripción", max_length=200, blank=True)
    cantidad = models.DecimalField(max_digits=8, decimal_places=2, default=1)
    precio_unitario = models.DecimalField(
        "precio unitario", max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Si lo dejás vacío se usa el precio del catálogo.",
    )

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.descripcion

    @property
    def subtotal(self):
        return ((self.cantidad or 0) * (self.precio_unitario or 0)).quantize(Decimal("0.01"))

    def _completar(self):
        if self.cantidad is None or self.cantidad <= 0:
            raise ValidationError({"cantidad": "La cantidad debe ser mayor a cero."})
        if self.tipo == self.Tipo.SERVICIO:
            if not self.servicio_id:
                raise ValidationError({"servicio": "Elegí un servicio."})
            self.repuesto = None
            self.descripcion = self.descripcion or self.servicio.nombre
            if self.precio_unitario is None:
                self.precio_unitario = self.servicio.precio_base
        elif self.tipo == self.Tipo.REPUESTO:
            if not self.repuesto_id:
                raise ValidationError({"repuesto": "Elegí un repuesto."})
            if self.cantidad != int(self.cantidad):
                raise ValidationError({"cantidad": "Los repuestos se cuentan en unidades enteras."})
            self.servicio = None
            self.descripcion = self.descripcion or self.repuesto.nombre
            if self.precio_unitario is None:
                self.precio_unitario = self.repuesto.precio_venta
        else:
            self.servicio = None
            self.repuesto = None
            if not self.descripcion:
                raise ValidationError({"descripcion": "Describí el trabajo o concepto."})
            if self.precio_unitario is None:
                raise ValidationError({"precio_unitario": "Indicá el precio."})

    def clean(self):
        self._completar()

    def save(self, *args, **kwargs):
        self._completar()
        super().save(*args, **kwargs)

    def descontar(self):
        repuesto = Repuesto.objects.select_for_update().get(pk=self.repuesto_id)
        cantidad = int(self.cantidad)
        if repuesto.stock < cantidad:
            raise ValidationError(
                f"Stock insuficiente de «{repuesto.nombre}»: hay {repuesto.stock} y la orden necesita {cantidad}. "
                "Cargá el ingreso del repuesto en Repuestos y volvé a intentar."
            )
        Repuesto.objects.filter(pk=repuesto.pk).update(stock=F("stock") - cantidad)

    def devolver(self):
        Repuesto.objects.filter(pk=self.repuesto_id).update(stock=F("stock") + int(self.cantidad))


class CambioEstado(models.Model):
    orden = models.ForeignKey(Orden, on_delete=models.CASCADE, related_name="cambios")
    estado = models.CharField(max_length=20, choices=Orden.Estado.choices)
    comentario = models.CharField("mensaje para el cliente", max_length=250, blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["fecha", "id"]

    def __str__(self):
        return f"{self.orden.codigo}: {self.get_estado_display()}"


class Pago(models.Model):
    class Metodo(models.TextChoices):
        EFECTIVO = "efectivo", "Efectivo"
        TRANSFERENCIA = "transferencia", "Transferencia"
        DEBITO = "debito", "Tarjeta de débito"
        CREDITO = "credito", "Tarjeta de crédito"
        BILLETERA = "billetera", "Billetera virtual"

    class Concepto(models.TextChoices):
        SENIA = "senia", "Seña"
        PARCIAL = "parcial", "Pago parcial"
        SALDO = "saldo", "Cancelación de saldo"

    orden = models.ForeignKey(Orden, on_delete=models.PROTECT, related_name="pagos")
    monto = models.DecimalField(max_digits=10, decimal_places=2)
    metodo = models.CharField("medio de pago", max_length=15, choices=Metodo.choices, default=Metodo.EFECTIVO)
    concepto = models.CharField(max_length=10, choices=Concepto.choices, default=Concepto.PARCIAL)
    nota = models.CharField(max_length=200, blank=True)
    fecha = models.DateTimeField(default=timezone.now)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-fecha"]

    def __str__(self):
        return f"{self.orden.codigo}: {self.monto}"

    def clean(self):
        if self.monto is None:
            return
        if self.monto <= 0:
            raise ValidationError({"monto": "El monto debe ser mayor a cero."})
        if self.orden_id and self.orden.total > 0 and self.monto > self.orden.saldo:
            raise ValidationError({"monto": f"El monto supera el saldo pendiente ({self.orden.saldo})."})


class Turno(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = "pendiente", "Pendiente"
        CONFIRMADO = "confirmado", "Confirmado"
        CUMPLIDO = "cumplido", "Cumplido"
        CANCELADO = "cancelado", "Cancelado"

    ACTIVOS = ("pendiente", "confirmado")

    vehiculo = models.ForeignKey(Vehiculo, on_delete=models.CASCADE, related_name="turnos")
    fecha_hora = models.DateTimeField("fecha y hora")
    motivo = models.CharField(max_length=200)
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.PENDIENTE)
    orden = models.OneToOneField(Orden, null=True, blank=True, on_delete=models.SET_NULL, related_name="turno")
    origen = models.CharField(max_length=10, default="interno", editable=False)
    google_event_id = models.CharField(max_length=200, blank=True, editable=False)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["fecha_hora"]

    def __str__(self):
        return f"{timezone.localtime(self.fecha_hora):%d/%m/%Y %H:%M} - {self.vehiculo}"

    def get_absolute_url(self):
        return reverse("turno_lista")

    def clean(self):
        if not self.fecha_hora or self.estado not in self.ACTIVOS:
            return
        local = timezone.localtime(self.fecha_hora)
        if self._state.adding and self.fecha_hora < timezone.now():
            raise ValidationError({"fecha_hora": "La fecha del turno ya pasó."})
        if local.weekday() not in settings.DIAS_ATENCION:
            raise ValidationError({"fecha_hora": "El taller no atiende ese día."})
        if not (settings.HORA_APERTURA <= local.hour < settings.HORA_CIERRE):
            raise ValidationError(
                {"fecha_hora": f"El horario de atención es de {settings.HORA_APERTURA} a {settings.HORA_CIERRE} h."}
            )
        mismos = Turno.objects.filter(estado__in=self.ACTIVOS, fecha_hora__date=local.date()).exclude(pk=self.pk)
        if mismos.count() >= settings.MAX_TURNOS_DIA:
            raise ValidationError({"fecha_hora": f"Ese día ya tiene el máximo de {settings.MAX_TURNOS_DIA} turnos."})
        if mismos.filter(fecha_hora=self.fecha_hora).exists():
            raise ValidationError({"fecha_hora": "Ya hay un turno en ese horario."})


class Solicitud(models.Model):
    """Pedidos que llegan desde el sitio público: turnos de diagnóstico o consultas."""

    class Tipo(models.TextChoices):
        TURNO = "turno", "Pedido de turno"
        CONSULTA = "consulta", "Consulta"

    class Estado(models.TextChoices):
        NUEVA = "nueva", "Nueva"
        ATENDIDA = "atendida", "Atendida"

    tipo = models.CharField(max_length=10, choices=Tipo.choices, default=Tipo.TURNO)
    nombre = models.CharField(max_length=120)
    telefono = models.CharField(max_length=25)
    email = models.EmailField(blank=True)
    patente = models.CharField(max_length=12, blank=True)
    vehiculo = models.CharField("marca y modelo", max_length=120, blank=True)
    servicio = models.CharField(max_length=60, blank=True)
    fecha_preferida = models.DateField("fecha preferida", null=True, blank=True)
    mensaje = models.TextField(blank=True)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.NUEVA)
    google_event_id = models.CharField(max_length=200, blank=True, editable=False)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado"]
        verbose_name_plural = "solicitudes"

    def __str__(self):
        return f"{self.get_tipo_display()} de {self.nombre}"

    def save(self, *args, **kwargs):
        self.telefono = normalizar_telefono(self.telefono)
        self.patente = "".join(self.patente.split()).upper()
        super().save(*args, **kwargs)


# ---------------------------------------------------------------- tienda
def generar_codigo_pedido():
    """Código público del pedido de la tienda, con el mismo criterio que el de las reparaciones."""
    while True:
        codigo = "PED-" + "".join(secrets.choice(ALFABETO) for _ in range(8))
        if not Pedido.objects.filter(codigo=codigo).exists():
            return codigo


class Pedido(models.Model):
    """Compra hecha en la tienda. El stock se reserva al crear el pedido y se devuelve si se cancela."""

    class Estado(models.TextChoices):
        PENDIENTE = "pendiente", "Pendiente de pago"
        PAGADO = "pagado", "Pagado"
        LISTO = "listo", "Listo"
        ENTREGADO = "entregado", "Entregado"
        CANCELADO = "cancelado", "Cancelado"

    class Entrega(models.TextChoices):
        RETIRO = "retiro", "Retiro en el taller"
        ENVIO = "envio", "Envío a domicilio"

    class Metodo(models.TextChoices):
        TALLER = "taller", "Pago en el taller al retirar"
        TRANSFERENCIA = "transferencia", "Transferencia bancaria"

    codigo = models.CharField(max_length=12, unique=True, editable=False)
    nombre = models.CharField(max_length=120)
    telefono = models.CharField(max_length=25)
    email = models.EmailField(blank=True)
    entrega = models.CharField("entrega", max_length=10, choices=Entrega.choices, default=Entrega.RETIRO)
    direccion = models.CharField("dirección de entrega", max_length=200, blank=True)
    localidad = models.CharField(max_length=80, blank=True)
    metodo_pago = models.CharField("forma de pago", max_length=15, choices=Metodo.choices, default=Metodo.TALLER)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.PENDIENTE)
    costo_envio = models.DecimalField("costo de envío", max_digits=10, decimal_places=2, default=0)
    notas = models.TextField("aclaraciones", blank=True)
    avisar_whatsapp = models.BooleanField("avisarme por WhatsApp", default=True)
    pagado_en = models.DateTimeField(null=True, blank=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado"]

    def __str__(self):
        return f"{self.codigo} - {self.nombre}"

    def save(self, *args, **kwargs):
        if not self.codigo:
            self.codigo = generar_codigo_pedido()
        self.telefono = normalizar_telefono(self.telefono)
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("pedido_panel", args=[self.pk])

    @property
    def url_publica(self):
        return f"{settings.SITE_URL}{reverse('pedido_detalle', args=[self.codigo])}"

    @property
    def subtotal(self):
        return sum((i.subtotal for i in self.items.all()), Decimal("0.00"))

    @property
    def total(self):
        return self.subtotal + (self.costo_envio or 0)

    @property
    def estado_texto(self):
        if self.estado == self.Estado.LISTO:
            return "Listo para retirar" if self.entrega == self.Entrega.RETIRO else "Enviado"
        return self.get_estado_display()

    def acciones(self):
        """Cambios de estado posibles desde el estado actual: lista de (estado, texto del botón)."""
        listo = "Marcar listo para retirar" if self.entrega == self.Entrega.RETIRO else "Marcar como enviado"
        cancelar = (self.Estado.CANCELADO, "Cancelar pedido")
        if self.estado == self.Estado.PENDIENTE:
            acciones = [(self.Estado.PAGADO, "Confirmar pago")]
            # Pagando en el taller no hay nada que confirmar antes: se cobra al retirar
            if self.metodo_pago == self.Metodo.TALLER and self.entrega == self.Entrega.RETIRO:
                acciones.append((self.Estado.LISTO, listo))
            return acciones + [cancelar]
        if self.estado == self.Estado.PAGADO:
            return [(self.Estado.LISTO, listo), cancelar]
        if self.estado == self.Estado.LISTO:
            return [(self.Estado.ENTREGADO, "Marcar entregado"), cancelar]
        return []

    @transaction.atomic
    def cambiar_estado(self, nuevo):
        if nuevo not in [a for a, _ in self.acciones()]:
            raise ValidationError("Ese cambio de estado no es válido para este pedido.")
        if nuevo == self.Estado.CANCELADO:
            for item in self.items.all():
                Repuesto.objects.filter(pk=item.repuesto_id).update(stock=F("stock") + item.cantidad)
        if nuevo == self.Estado.PAGADO or (nuevo == self.Estado.ENTREGADO and not self.pagado_en):
            self.pagado_en = timezone.now()  # pagando en el taller, se cobra al entregar
        self.estado = nuevo
        self.save(update_fields=["estado", "pagado_en"])


class ItemPedido(models.Model):
    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name="items")
    repuesto = models.ForeignKey(Repuesto, on_delete=models.PROTECT, related_name="ventas")
    descripcion = models.CharField(max_length=200)  # copia del nombre al momento de la compra
    cantidad = models.PositiveIntegerField(default=1)
    precio_unitario = models.DecimalField(max_digits=10, decimal_places=2)  # copia del precio al momento de la compra

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.cantidad} x {self.descripcion}"

    @property
    def subtotal(self):
        return (self.cantidad * self.precio_unitario).quantize(Decimal("0.01"))
