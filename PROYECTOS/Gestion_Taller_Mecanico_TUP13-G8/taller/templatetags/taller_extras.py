from decimal import Decimal

from django import template

register = template.Library()


@register.filter
def dinero(valor):
    """1234.5 -> $ 1.234,50"""
    try:
        valor = Decimal(valor or 0)
    except Exception:
        return valor
    texto = f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"$ {texto}"


@register.filter
def patente_parcial(patente):
    """Oculta el centro de la patente en la página pública: AB123CD -> AB***CD"""
    if not patente or len(patente) < 5:
        return patente
    return patente[:2] + "*" * (len(patente) - 4) + patente[-2:]
