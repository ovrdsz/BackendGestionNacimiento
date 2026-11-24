import logging
from datetime import timedelta

from django.utils import timezone

from .models import AccionAuditoria, RegistroAuditoria

logger = logging.getLogger(__name__)

# Una misma persona puede refrescar o reabrir el ticket varias veces seguidas;
# se registra una sola apertura durante esta ventana para no inflar el historial.
VENTANA_APERTURA_TICKET = timedelta(minutes=10)


def registrar_actividad(
    usuario,
    accion,
    entidad='',
    entidad_id='',
    detalle='',
    metodo='',
    ruta='',
    estado_http=None,
):
    """Guarda un movimiento en el registro de auditoría.

    Nunca interrumpe la operación auditada: si la escritura falla, la acción del
    usuario se conserva y el fallo queda en el log del servidor.
    shortcut: registro best-effort; si se exige no perder eventos, encolar la
    escritura y verificarla antes de responder.
    """
    if usuario is not None and not getattr(usuario, 'is_authenticated', False):
        usuario = None

    try:
        return RegistroAuditoria.objects.create(
            usuario=usuario,
            usuario_nombre=getattr(usuario, 'nombre', '') or '',
            usuario_rol=getattr(usuario, 'rol', '') or '',
            accion=accion,
            entidad=str(entidad or '')[:80],
            entidad_id=str(entidad_id or '')[:80],
            detalle=str(detalle or '')[:500],
            metodo=str(metodo or '')[:10],
            ruta=str(ruta or '')[:500],
            estado_http=estado_http,
        )
    except Exception:
        logger.exception('No se pudo guardar el registro de auditoría.')
        return None


def registrar_apertura_ticket(usuario, ticket, ruta=''):
    """Registra la apertura real de un ticket, sin repetir la misma visita."""
    if usuario is None or not getattr(usuario, 'is_authenticated', False):
        return None

    reciente = RegistroAuditoria.objects.filter(
        usuario=usuario,
        accion=AccionAuditoria.VER_TICKET,
        entidad='Ticket',
        entidad_id=str(ticket.codigo)[:80],
        created_at__gte=timezone.now() - VENTANA_APERTURA_TICKET,
    ).exists()
    if reciente:
        return None

    return registrar_actividad(
        usuario,
        AccionAuditoria.VER_TICKET,
        entidad='Ticket',
        entidad_id=ticket.codigo,
        detalle='Apertura del ticket',
        metodo='POST',
        ruta=ruta,
        estado_http=204,
    )
