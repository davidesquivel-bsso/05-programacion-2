from django import forms
from django.contrib.auth import get_user_model

from .models import (Cliente, ItemOrden, Orden, Pago, Pedido, Repuesto, Servicio, Solicitud, Turno, Vehiculo,
                     normalizar_telefono)
from .sitio import SERVICIOS_CHOICES

User = get_user_model()


class ClienteForm(forms.ModelForm):
    class Meta:
        model = Cliente
        fields = ["nombre", "apellido", "telefono", "email", "documento", "direccion", "acepta_whatsapp", "notas"]
        widgets = {"notas": forms.Textarea(attrs={"rows": 3})}

    def clean_telefono(self):
        tel = normalizar_telefono(self.cleaned_data["telefono"])
        if not 8 <= len(tel) <= 15:
            raise forms.ValidationError("Ingresá un teléfono válido, con código de país (entre 8 y 15 dígitos).")
        return tel


class VehiculoForm(forms.ModelForm):
    class Meta:
        model = Vehiculo
        fields = ["cliente", "patente", "marca", "modelo", "anio", "color", "kilometraje"]


class ServicioForm(forms.ModelForm):
    class Meta:
        model = Servicio
        fields = ["nombre", "descripcion", "precio_base", "horas_estimadas", "activo"]
        widgets = {"descripcion": forms.Textarea(attrs={"rows": 3})}


class RepuestoForm(forms.ModelForm):
    class Meta:
        model = Repuesto
        fields = ["codigo", "nombre", "proveedor", "stock", "stock_minimo", "precio_costo", "precio_venta",
                  "en_tienda", "categoria", "descripcion", "imagen"]
        widgets = {"descripcion": forms.Textarea(attrs={"rows": 3})}
        help_texts = {"en_tienda": "Si lo marcás, aparece en la tienda pública con su precio de venta y el stock actual.",
                      "imagen": "JPG, PNG o WebP de hasta 3 MB."}

    def clean_imagen(self):
        imagen = self.cleaned_data.get("imagen")
        if imagen and hasattr(imagen, "size") and imagen.size > 3 * 1024 * 1024:
            raise forms.ValidationError("La foto pesa más de 3 MB. Reducila antes de subirla.")
        return imagen


class CheckoutForm(forms.ModelForm):
    """Datos del comprador en la tienda pública. `web` es un campo trampa para robots: debe quedar vacío."""
    web = forms.CharField(required=False, widget=forms.TextInput(attrs={"tabindex": "-1", "autocomplete": "off"}))

    class Meta:
        model = Pedido
        fields = ["nombre", "telefono", "email", "entrega", "direccion", "localidad", "metodo_pago", "notas", "avisar_whatsapp"]
        labels = {"nombre": "Nombre y apellido", "telefono": "Teléfono (con código de área)", "email": "Email (opcional)",
                  "entrega": "¿Cómo lo recibís?", "direccion": "Calle y número", "metodo_pago": "¿Cómo pagás?",
                  "notas": "Aclaraciones (opcional)", "avisar_whatsapp": "Avisarme por WhatsApp cuando mi pedido esté listo"}
        widgets = {"entrega": forms.RadioSelect, "metodo_pago": forms.RadioSelect, "notas": forms.Textarea(attrs={"rows": 2})}

    def clean_telefono(self):
        tel = normalizar_telefono(self.cleaned_data["telefono"])
        if not 8 <= len(tel) <= 15:
            raise forms.ValidationError("Ingresá un teléfono válido, con código de área.")
        return tel

    def clean_web(self):
        if self.cleaned_data.get("web"):
            raise forms.ValidationError("Pedido rechazado.")
        return ""

    def clean(self):
        datos = super().clean()
        entrega = datos.get("entrega")
        if entrega == Pedido.Entrega.ENVIO:
            if not datos.get("direccion"):
                self.add_error("direccion", "Indicá la dirección para el envío.")
            if not datos.get("localidad"):
                self.add_error("localidad", "Indicá la localidad.")
            if datos.get("metodo_pago") == Pedido.Metodo.TALLER:
                self.add_error("metodo_pago", "Para envíos a domicilio el pago es por transferencia.")
        elif entrega == Pedido.Entrega.RETIRO:
            datos["direccion"] = datos["localidad"] = ""
        return datos


class MecanicoChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return obj.get_full_name() or obj.get_username()


class OrdenForm(forms.ModelForm):
    mecanico = MecanicoChoiceField(queryset=User.objects.none(), required=False, label="Mecánico asignado")

    class Meta:
        model = Orden
        fields = ["vehiculo", "mecanico", "problema", "kilometraje_ingreso", "fecha_estimada", "observaciones_internas"]
        widgets = {
            "problema": forms.Textarea(attrs={"rows": 3}),
            "observaciones_internas": forms.Textarea(attrs={"rows": 3}),
            "fecha_estimada": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["mecanico"].queryset = User.objects.filter(is_active=True).order_by("first_name", "username")
        self.fields["vehiculo"].queryset = Vehiculo.objects.select_related("cliente")


class ItemForm(forms.ModelForm):
    class Meta:
        model = ItemOrden
        fields = ["tipo", "servicio", "repuesto", "descripcion", "cantidad", "precio_unitario"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["servicio"].queryset = Servicio.objects.filter(activo=True)
        self.fields["servicio"].required = False
        self.fields["repuesto"].required = False


class PresupuestoForm(forms.ModelForm):
    class Meta:
        model = Orden
        fields = ["presupuesto_notas", "presupuesto_validez_dias"]
        widgets = {"presupuesto_notas": forms.Textarea(attrs={"rows": 2})}


class CambioEstadoForm(forms.Form):
    estado = forms.ChoiceField(choices=Orden.Estado.choices)
    comentario = forms.CharField(
        max_length=250, required=False, label="Mensaje para el cliente",
        help_text="Se muestra en el seguimiento público y se envía por WhatsApp.",
    )
    notificar = forms.BooleanField(required=False, initial=True, label="Avisar por WhatsApp")


class PagoForm(forms.ModelForm):
    class Meta:
        model = Pago
        fields = ["monto", "metodo", "concepto", "nota"]


class TurnoForm(forms.ModelForm):
    class Meta:
        model = Turno
        fields = ["vehiculo", "fecha_hora", "motivo", "estado"]
        widgets = {"fecha_hora": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["fecha_hora"].input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"]
        self.fields["vehiculo"].queryset = Vehiculo.objects.select_related("cliente")


class SolicitudForm(forms.ModelForm):
    """Formulario público (turno o consulta). `web` es un campo trampa para robots: debe quedar vacío."""
    web = forms.CharField(required=False, widget=forms.TextInput(attrs={"tabindex": "-1", "autocomplete": "off"}))

    class Meta:
        model = Solicitud
        fields = ["nombre", "telefono", "email", "patente", "vehiculo", "servicio", "fecha_preferida", "mensaje"]
        labels = {"nombre": "Nombre y apellido", "telefono": "Teléfono (con código de área)", "patente": "Patente",
                  "vehiculo": "Marca y modelo", "servicio": "¿Qué necesitás?", "mensaje": "Contanos qué le pasa al vehículo"}
        widgets = {"fecha_preferida": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "mensaje": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, consulta=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.consulta = consulta
        self.fields["servicio"] = forms.ChoiceField(choices=[("", "Elegí una opción")] + SERVICIOS_CHOICES, required=False,
                                                    label="¿Qué necesitás?")
        if consulta:
            for campo in ("patente", "vehiculo", "fecha_preferida", "servicio"):
                del self.fields[campo]
            self.fields["mensaje"].required = True
            self.fields["mensaje"].label = "Tu consulta"
        else:
            self.fields["patente"].required = True

    def clean_telefono(self):
        tel = normalizar_telefono(self.cleaned_data["telefono"])
        if not 8 <= len(tel) <= 15:
            raise forms.ValidationError("Ingresá un teléfono válido, con código de área.")
        return tel

    def clean_fecha_preferida(self):
        from django.utils import timezone
        fecha = self.cleaned_data.get("fecha_preferida")
        if fecha and fecha < timezone.localdate():
            raise forms.ValidationError("Elegí una fecha de hoy en adelante.")
        return fecha

    def clean_web(self):
        if self.cleaned_data.get("web"):
            raise forms.ValidationError("Solicitud rechazada.")
        return ""
