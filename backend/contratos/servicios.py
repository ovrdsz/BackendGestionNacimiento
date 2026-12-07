import re

from django.db import transaction
from django.utils import timezone

from configuracion.servicios import plantilla_codigo_contrato

from .models import Contrato

TOKEN = re.compile(r'\{YYYY\}|\{SEQ(?::(\d+))?\}')


def validar_plantilla_codigo(plantilla):
    """Valida que la plantilla solo use {YYYY}, {SEQ} o {SEQ:n} e incluya {SEQ}."""
    if '{SEQ' not in plantilla:
        raise ValueError('La plantilla debe incluir {SEQ}.')
    if plantilla.count('{SEQ') > 1 or plantilla.count('{YYYY}') > 1:
        raise ValueError('La plantilla no puede repetir {SEQ} ni {YYYY}.')
    restante = TOKEN.sub('', plantilla)
    if '{' in restante or '}' in restante:
        raise ValueError('La plantilla solo admite {YYYY}, {SEQ} y {SEQ:n}.')
    if any(valor and not 1 <= int(valor) <= 9 for valor in TOKEN.findall(plantilla)):
        raise ValueError('El relleno de {SEQ:n} debe estar entre 1 y 9.')


def _patron(plantilla):
    partes = []
    ultimo = 0
    for token in TOKEN.finditer(plantilla):
        partes.append(re.escape(plantilla[ultimo:token.start()]))
        if token.group(0).startswith('{YYYY'):
            partes.append(r'(?P<anio>\d{4})')
        else:
            partes.append(r'(?P<seq>\d{%s,})' % (token.group(1) or 3))
        ultimo = token.end()
    partes.append(re.escape(plantilla[ultimo:]))
    return re.compile('^' + ''.join(partes) + '$')


def _rellenar(plantilla, anio, numero):
    def reemplazo(token):
        if token.group(0).startswith('{YYYY'):
            return str(anio)
        return str(numero).zfill(int(token.group(1) or 3))

    return TOKEN.sub(reemplazo, plantilla)


@transaction.atomic
def generar_codigo_contrato(anio=None, plantilla=None):
    """Genera el siguiente código de contrato según la plantilla configurada."""
    anio = anio or timezone.localdate().year
    plantilla = plantilla or plantilla_codigo_contrato()
    patron = _patron(plantilla)

    # shortcut: recorre todos los códigos existentes; con miles de contratos
    # conviene una tabla de correlativos por año y plantilla.
    maximo = 0
    for codigo in Contrato.objects.values_list('codigo', flat=True):
        coincidencia = patron.match(codigo)
        if not coincidencia:
            continue
        if 'anio' in patron.groupindex and int(coincidencia.group('anio')) != anio:
            continue
        maximo = max(maximo, int(coincidencia.group('seq')))

    numero = maximo + 1
    while True:
        codigo = _rellenar(plantilla, anio, numero)
        if not Contrato.objects.filter(codigo__iexact=codigo).exists():
            return codigo
        numero += 1
