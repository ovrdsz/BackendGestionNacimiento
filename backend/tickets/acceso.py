from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied

from usuarios.models import RolUsuario
from usuarios.acceso import es_administrador, empresa_supervisor_id
from .models import Ticket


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
    if usuario.rol in (RolUsuario.DIRECTOR, RolUsuario.USUARIO_MUNICIPAL):
        if not usuario.area_id or not usuario.area.activo:
            return qs.none()
        return qs.filter(area_id=usuario.area_id).filter(
            Q(es_borrador=False) | Q(creado_por_id=usuario.pk)
        )
    return qs.none()


def obtener_ticket_visible(usuario, identificador):
    qs = tickets_visibles(usuario).select_related(
        'empresa', 'area', 'supervisor', 'supervisor__usuario',
        'contrato', 'prioridad', 'creado_por',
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
        )
    )


def validar_participacion(usuario, ticket):
    if not puede_participar(usuario, ticket):
        raise PermissionDenied('No tienes permiso para participar en este ticket.')


def validar_area_creacion(usuario, area):
    if usuario.rol == RolUsuario.SUPERVISOR_EMPRESA:
        raise PermissionDenied('Los supervisores de empresa no pueden crear tickets.')
    if not es_administrador(usuario):
        if not usuario.area_id or not usuario.area.activo:
            raise PermissionDenied('Solicita al administrador la asignación de un área municipal activa.')
        if area is None or area.pk != usuario.area_id:
            raise PermissionDenied('Solo puedes crear tickets de tu área municipal.')


def validar_generacion_enlace(usuario, ticket):
    validar_participacion(usuario, ticket)
    if usuario.rol not in (RolUsuario.ADMINISTRADOR, RolUsuario.DIRECTOR):
        raise PermissionDenied('Solo el administrador o el director del área pueden generar enlaces de consulta.')


def puede_recibir_notificacion(usuario, ticket):
    return tickets_visibles(usuario).filter(pk=ticket.pk).exists()
