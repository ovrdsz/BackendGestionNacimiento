from django.utils.dateparse import parse_date
from rest_framework.exceptions import ValidationError


def fecha_query(valor, nombre):
    if valor in (None, ''):
        return None
    if not isinstance(valor, str):
        raise ValidationError({
            nombre: 'Fecha inválida. Usa el formato YYYY-MM-DD.',
        })
    try:
        fecha = parse_date(valor.strip())
    except (TypeError, ValueError):
        fecha = None
    if fecha is None:
        raise ValidationError({
            nombre: 'Fecha inválida. Usa el formato YYYY-MM-DD.',
        })
    return fecha


def texto_request(request, *claves, default=''):
    for clave in claves:
        valor = request.data.get(clave)
        if valor is None:
            continue
        if not isinstance(valor, str):
            raise ValidationError({clave: 'El texto debe ser una cadena.'})
        if valor:
            return valor
    return default
