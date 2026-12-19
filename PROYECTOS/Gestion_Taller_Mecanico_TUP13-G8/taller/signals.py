from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from . import calendario
from .models import Solicitud, Turno


@receiver(post_save, sender=Turno)
def turno_guardado(sender, instance, raw=False, **kwargs):
    if not raw:
        calendario.sincronizar_turno(instance)


@receiver(post_delete, sender=Turno)
def turno_borrado(sender, instance, **kwargs):
    calendario.quitar_de_google(instance)


@receiver(post_save, sender=Solicitud)
def solicitud_guardada(sender, instance, raw=False, **kwargs):
    if not raw:
        calendario.sincronizar_solicitud(instance)


@receiver(post_delete, sender=Solicitud)
def solicitud_borrada(sender, instance, **kwargs):
    calendario.quitar_de_google(instance)
