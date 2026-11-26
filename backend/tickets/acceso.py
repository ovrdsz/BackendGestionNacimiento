from datetime import timedelta

from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from usuarios.models import RolUsuario
from usuarios.acceso import es_administrador, empresa_supervisor_id
from .models import Ticket, TicketActuacion, EstadoTicket, TipoActuacion


def filtrar_por_supervisor_respuesta(queryset, valor):
    if not valor:
        return queryset
    autores = Q(usuario_id=int(valor)) if str(valor).isdigit() else (
        Q(usuario__rut__iexact=valor) | Q(usuario__nombre__icontains=valor)
    )
    respuestas = TicketActuacion.objects.filter(tipo=TipoActuacion.RESPUESTA_EMPRESA).filter(autores)
    return queryset.filter(pk__in=respuestas.values('ticket_id'))


def tickets_visibles(usuario, queryset=None):
    """Alcance obligatorio, aplicado antes de cualquier filtro de búsqueda."""
    qs = Ticket.objects.all() if queryset is None else queryset
    if not usuario.is_authenticated or not usuario.is_active:
        return qs.none()
    if es_administrador(usuario):
        return qs
    if usuario.rol == RolUsuario.SUPERVISOR_EMPRESA:
        empresa_id = empresa_supervisor_id(usuario)
        if not empresa_id:
            return qs.none()
        return qs.filter(empresa_id=empresa_id, es_borrador=False)
    if usuario.rol == RolUsuario.DIRECTOR:
        return qs.filter(Q(es_borrador=False) | Q(creado_por_id=usuario.pk))
    if usuario.rol == RolUsuario.USUARIO_MUNICIPAL:
        ids = [area.pk for area in usuario.areas_activas()]
        if not ids:
            return qs.none()
        return qs.filter(area_id__in=ids).filter(
            Q(es_borrador=False) | Q(creado_por_id=usuario.pk)
        )
    return qs.none()


def obtener_ticket_visible(usuario, identificador):
    qs = tickets_visibles(usuario).select_related(
        'empresa', 'area', 'supervisor', 'supervisor__usuario',
        'contrato', 'prioridad', 'creado_por', 'responsable',
    )
    if str(identificador).isdigit():
        return get_object_or_404(qs, pk=int(identificador))
    return get_object_or_404(qs, codigo__iexact=identificador)


def puede_participar(usuario, ticket):
    return bool(
        tickets_visibles(usuario).filter(pk=ticket.pk).exists()
        and (
            usuario.rol in (
                RolUsuario.ADMINISTRADOR, RolUsuario.DIRECTOR,
                RolUsuario.SUPERVISOR_EMPRESA,
            )
            or ticket.creado_por_id == usuario.pk
            or ticket.responsable_id == usuario.pk
        )
    )


def validar_participacion(usuario, ticket):
    if not puede_participar(usuario, ticket):
        raise PermissionDenied('No tienes permiso para participar en este ticket.')


def puede_gestionar_ticket(usuario, ticket):
    return usuario.rol != RolUsuario.SUPERVISOR_EMPRESA and puede_participar(usuario, ticket)


def puede_reabrir_ticket(usuario, ticket):
    return puede_gestionar_ticket(usuario, ticket) and (
        es_administrador(usuario)
        or usuario.rol == RolUsuario.DIRECTOR
        or usuario.puede_reabrir
    )


def limite_edicion_ticket(ticket):
    from configuracion.servicios import minutos_edicion_ticket

    return ticket.fecha_creacion + timedelta(minutes=minutos_edicion_ticket())


def puede_editar_ticket(usuario, ticket):
    if ticket.es_borrador or not puede_participar(usuario, ticket):
        return False
    if usuario.rol == RolUsuario.ADMINISTRADOR:
        return True
    # El administrador conserva la edición por emergencia; el resto no edita estados finales.
    if ticket.estado in (EstadoTicket.SUBSANADO_CONFORME, EstadoTicket.CERRADO):
        return False
    if usuario.rol == RolUsuario.DIRECTOR:
        return True
    if usuario.rol != RolUsuario.USUARIO_MUNICIPAL:
        return False
    if ticket.creado_por_id != usuario.pk:
        return False
    return timezone.now() <= limite_edicion_ticket(ticket)


def acciones_permitidas(usuario, ticket):
    if ticket.es_borrador or not puede_gestionar_ticket(usuario, ticket):
        return []
    acciones = []
    if ticket.estado in (
        EstadoTicket.RESPONDIDO, EstadoTicket.VENCIDO, EstadoTicket.SUBSANADO_CONFORME,
    ):
        acciones.append(TipoActuacion.SOLICITUD_SUBSANACION.upper())
    if ticket.estado == EstadoTicket.RESPONDIDO:
        acciones.append(TipoActuacion.CONFORMIDAD.upper())
    if ticket.estado == EstadoTicket.SUBSANADO_CONFORME and ticket.fecha_subsanado:
        acciones.append(TipoActuacion.CIERRE.upper())
    if ticket.estado == EstadoTicket.CERRADO and puede_reabrir_ticket(usuario, ticket):
        acciones.append(TipoActuacion.REAPERTURA.upper())
    return acciones


def validar_area_creacion(usuario, area):
    if usuario.rol == RolUsuario.SUPERVISOR_EMPRESA:
        raise PermissionDenied('Los supervisores de empresa no pueden crear tickets.')
    if es_administrador(usuario) or usuario.rol == RolUsuario.DIRECTOR:
        return
    ids = {area_usuario.pk for area_usuario in usuario.areas_activas()}
    if not ids:
        raise PermissionDenied('Solicita al administrador la asignación de un área municipal activa.')
    if area is None or area.pk not in ids:
        raise PermissionDenied('Solo puedes crear tickets de tus áreas municipales.')


def validar_responsable_ticket(responsable, area):
    if responsable is None:
        return
    if responsable.rol == RolUsuario.SUPERVISOR_EMPRESA:
        raise ValidationError({'responsable_id': 'El responsable debe ser un usuario municipal.'})
    if not responsable.is_active:
        raise ValidationError({'responsable_id': 'El responsable seleccionado está inactivo.'})
    if responsable.rol == RolUsuario.USUARIO_MUNICIPAL:
        if area is None or area.pk not in responsable.ids_areas():
            raise ValidationError({'responsable_id': 'El responsable no está asignado al área del ticket.'})


def validar_generacion_enlace(usuario, ticket):
    validar_participacion(usuario, ticket)
    if usuario.rol not in (RolUsuario.ADMINISTRADOR, RolUsuario.DIRECTOR):
        raise PermissionDenied('Solo el administrador o el director del área pueden generar enlaces de consulta.')


def puede_recibir_notificacion(usuario, ticket):
    return tickets_visibles(usuario).filter(pk=ticket.pk).exists()
