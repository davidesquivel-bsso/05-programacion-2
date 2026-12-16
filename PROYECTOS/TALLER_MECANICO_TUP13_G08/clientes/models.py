from datetime import date

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models

validar_dni = RegexValidator(
    r"^\d{7,8}$",
    "El DNI debe tener 7 u 8 numeros, sin puntos.",
)

validar_patente = RegexValidator(
    r"^([A-Z]{3}\d{3}|[A-Z]{2}\d{3}[A-Z]{2})$",
    "La patente debe tener formato ABC123 o AB123CD.",
)


class Cliente(models.Model):
    nombre = models.CharField(max_length=100)
    dni = models.CharField("DNI", max_length=8, unique=True, validators=[validar_dni])

    class Meta:
        ordering = ["nombre"]

    def __str__(self):
        return f"{self.nombre} ({self.dni})"


class Vehiculo(models.Model):
    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, related_name="vehiculos")
    patente = models.CharField(max_length=7, unique=True, validators=[validar_patente])
    marca = models.CharField(max_length=50)
    anio = models.PositiveIntegerField("año")

    class Meta:
        ordering = ["patente"]

    def clean_fields(self, exclude=None):
        if self.patente:
            self.patente = self.patente.replace(" ", "").upper()
        super().clean_fields(exclude=exclude)

    def clean(self):
        anio_maximo = date.today().year + 1
        if self.anio and not 1950 <= self.anio <= anio_maximo:
            raise ValidationError({"anio": f"El año debe estar entre 1950 y {anio_maximo}."})

    def __str__(self):
        return f"{self.patente} - {self.marca}"