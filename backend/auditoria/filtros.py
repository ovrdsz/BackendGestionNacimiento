from django.db.models import Q
from django.utils.dateparse import parse_date

from .models import RegistroAuditoria


def filtrar_auditoria(request):
    qs = RegistroAuditoria.objects.select_related('usuario').all()

    usuario = request.query_params.get('usuario')
    if usuario:
        if usuario.isdigit():
            qs = qs.filter(usuario_id=int(usuario))
        else:
            qs = qs.filter(usuario_nombre__icontains=usuario)

    accion = request.query_params.get('accion')
    if accion:
        qs = qs.filter(accion=accion)

    entidad = request.query_params.get('entidad')
    if entidad:
        qs = qs.filter(entidad__iexact=entidad)

    q = request.query_params.get('q')
    if q:
        qs = qs.filter(
            Q(usuario_nombre__icontains=q)
            | Q(entidad_id__icontains=q)
            | Q(detalle__icontains=q)
        )

    desde = parse_date(request.query_params.get('desde') or '')
    if desde:
        qs = qs.filter(created_at__date__gte=desde)

    hasta = parse_date(request.query_params.get('hasta') or '')
    if hasta:
        qs = qs.filter(created_at__date__lte=hasta)

    return qs
