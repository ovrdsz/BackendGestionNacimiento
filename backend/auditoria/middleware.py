import re

from .models import AccionAuditoria
from .servicios import registrar_actividad

# Rutas cuya escritura se registra de forma explícita en su vista, porque el
# middleware no puede conocer el identificador generado (ticket) ni el actor.
RUTAS_EXPLICITAS = (
    re.compile(r'^auth/'),
    re.compile(r'^tickets/?$'),
    re.compile(r'^tickets/[^/]+/visto/?$'),
    re.compile(r'^consulta/'),
    re.compile(r'^public/tickets/'),
    re.compile(r'^auditoria/'),
    re.compile(r'^notificaciones/marcar-leidas/?$'),
)

# El autoguardado de borradores escribiría un evento por cada pausa del
# formulario; solo se audita su eliminación.
RUTAS_AUTOGUARDADO = re.compile(r'^borradores/')

DETALLE_TICKET = re.compile(r'^tickets/(?P<codigo>[^/]+)/?$')
ACCION_TICKET = re.compile(
    r'^tickets/(?P<codigo>[^/]+)/'
    r'(?P<accion>actuaciones|conformidad|conformity|cerrar|close|reabrir|reopen|'
    r'enlace-consulta|public-links)/?$'
)

ACCIONES_TICKET = {
    'actuaciones': AccionAuditoria.REGISTRAR_ACTUACION,
    'conformidad': AccionAuditoria.CONFORMIDAD,
    'conformity': AccionAuditoria.CONFORMIDAD,
    'cerrar': AccionAuditoria.CERRAR_TICKET,
    'close': AccionAuditoria.CERRAR_TICKET,
    'reabrir': AccionAuditoria.REABRIR_TICKET,
    'reopen': AccionAuditoria.REABRIR_TICKET,
    'enlace-consulta': AccionAuditoria.GENERAR_ENLACE,
    'public-links': AccionAuditoria.GENERAR_ENLACE,
}

ENTIDADES = {
    'tickets': 'Ticket',
    'borradores': 'Borrador',
    'usuarios': 'Usuario',
    'empresas': 'Empresa',
    'areas': 'Área',
    'prioridades': 'Prioridad',
    'destinatarios': 'Destinatario',
    'contratos': 'Contrato',
    'ordenes-compra': 'Orden de compra',
    'configuracion': 'Configuración',
    'parametros': 'Parámetro',
}


def _ruta_api(path):
    """Normaliza la ruta quitando el prefijo /api/ o /api/v1/."""
    for prefijo in ('/api/v1/', '/api/'):
        if path.startswith(prefijo):
            return path[len(prefijo):].strip('/')
    return None


def _entidad_e_id(segmentos):
    for indice in range(len(segmentos) - 1, -1, -1):
        entidad = ENTIDADES.get(segmentos[indice])
        if not entidad:
            continue
        resto = segmentos[indice + 1:]
        identificador = resto[0] if resto else ''
        return entidad, identificador
    return '', ''


def clasificar_evento(metodo, path, estado_http):
    """Devuelve (accion, entidad, entidad_id) o None si no corresponde auditar."""
    if path.startswith('/admin/'):
        if not 300 <= estado_http < 400 or metodo not in ('POST', 'PATCH', 'PUT', 'DELETE'):
            return None
        if path.startswith(('/admin/login/', '/admin/logout/')):
            return None
        if path.endswith('/delete/'):
            accion = AccionAuditoria.ELIMINAR
        elif path.endswith('/add/'):
            accion = AccionAuditoria.CREAR
        else:
            accion = AccionAuditoria.MODIFICAR
        return accion, 'Administración Django', ''

    ruta = _ruta_api(path)
    if ruta is None or estado_http >= 400:
        return None

    for patron in RUTAS_EXPLICITAS:
        if patron.match(ruta):
            return None

    if metodo == 'GET':
        return None

    if metodo not in ('POST', 'PATCH', 'PUT', 'DELETE'):
        return None

    if RUTAS_AUTOGUARDADO.match(ruta) and metodo != 'DELETE':
        return None

    coincidencia = ACCION_TICKET.match(ruta)
    if coincidencia:
        accion = ACCIONES_TICKET.get(coincidencia.group('accion'))
        if accion:
            return accion, 'Ticket', coincidencia.group('codigo')

    coincidencia = DETALLE_TICKET.match(ruta)
    if coincidencia and metodo in ('PATCH', 'PUT'):
        return AccionAuditoria.MODIFICAR_TICKET, 'Ticket', coincidencia.group('codigo')

    if metodo == 'POST':
        accion = AccionAuditoria.CREAR
    elif metodo == 'DELETE':
        accion = AccionAuditoria.ELIMINAR
    else:
        accion = AccionAuditoria.MODIFICAR

    entidad, identificador = _entidad_e_id(ruta.split('/'))
    return accion, entidad, identificador


class RegistroActividadMiddleware:
    """Registra en la base de datos cada escritura exitosa de la API."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        try:
            evento = clasificar_evento(request.method, request.path, response.status_code)
        except Exception:
            evento = None

        if evento:
            accion, entidad, entidad_id = evento
            registrar_actividad(
                getattr(request, 'user', None),
                accion,
                entidad=entidad,
                entidad_id=entidad_id,
                detalle=f'{request.method} {request.path} · HTTP {response.status_code}',
                metodo=request.method,
                ruta=request.path,
                estado_http=response.status_code,
            )

        return response
