import csv
from datetime import datetime

from django.http import HttpResponse
from django.utils import timezone
from rest_framework.views import APIView
from rest_framework.pagination import PageNumberPagination
from drf_spectacular.utils import extend_schema, OpenApiParameter, OpenApiTypes

from usuarios.models import RolUsuario
from usuarios.permisos import EsAdministradorMunicipal
from .filtros import filtrar_auditoria
from .models import AccionAuditoria
from .serializers import RegistroAuditoriaSerializer
from .servicios import registrar_actividad


class PaginacionAuditoria(PageNumberPagination):
    page_size = 50
    page_size_query_param = 'page_size'
    max_page_size = 200


def _celda_segura(valor):
    """Evita que un valor de la base se interprete como fórmula al abrir el CSV."""
    texto = '' if valor is None else str(valor)
    return f"'{texto}" if texto[:1] in ('=', '+', '-', '@', '\t', '\r') else texto


class AuditoriaListView(APIView):
    permission_classes = [EsAdministradorMunicipal]
    pagination_class = PaginacionAuditoria

    @extend_schema(
        summary='Listar el registro de auditoría',
        description='Historial de solo lectura de las acciones realizadas en la plataforma.',
        parameters=[
            OpenApiParameter('q', OpenApiTypes.STR, description='Búsqueda en usuario, identificador o detalle'),
            OpenApiParameter('usuario', OpenApiTypes.STR, description='ID o nombre del usuario'),
            OpenApiParameter('accion', OpenApiTypes.STR, description='Código de la acción'),
            OpenApiParameter('entidad', OpenApiTypes.STR, description='Tipo de registro afectado'),
            OpenApiParameter('desde', OpenApiTypes.DATE, description='Fecha inicial (YYYY-MM-DD)'),
            OpenApiParameter('hasta', OpenApiTypes.DATE, description='Fecha final (YYYY-MM-DD)'),
            OpenApiParameter('page', OpenApiTypes.INT, description='Número de página'),
            OpenApiParameter('page_size', OpenApiTypes.INT, description='Cantidad por página (por defecto 50)'),
        ],
        responses={200: RegistroAuditoriaSerializer(many=True)},
    )
    def get(self, request):
        queryset = filtrar_auditoria(request).order_by('-created_at', '-id')
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(queryset, request)
        serializer = RegistroAuditoriaSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class AuditoriaExportView(APIView):
    permission_classes = [EsAdministradorMunicipal]

    @extend_schema(
        summary='Exportar el registro de auditoría en CSV',
        description='Descarga el historial completo con los filtros aplicados.',
        parameters=[
            OpenApiParameter('q', OpenApiTypes.STR),
            OpenApiParameter('usuario', OpenApiTypes.STR),
            OpenApiParameter('accion', OpenApiTypes.STR),
            OpenApiParameter('entidad', OpenApiTypes.STR),
            OpenApiParameter('desde', OpenApiTypes.DATE),
            OpenApiParameter('hasta', OpenApiTypes.DATE),
        ],
        responses={(200, 'text/csv'): OpenApiTypes.BINARY},
    )
    def get(self, request):
        queryset = filtrar_auditoria(request).order_by('-created_at', '-id')
        total = queryset.count()

        respuesta = HttpResponse(content_type='text/csv; charset=utf-8')
        nombre = f'auditoria-{datetime.now():%Y%m%d-%H%M}.csv'
        respuesta['Content-Disposition'] = f'attachment; filename="{nombre}"'
        respuesta.write('\ufeff')

        roles = dict(RolUsuario.choices)
        escritor = csv.writer(respuesta, delimiter=';')
        escritor.writerow([
            'Fecha y hora', 'Usuario', 'Rol', 'Acción', 'Tipo de registro',
            'Identificador', 'Detalle', 'Método', 'Ruta', 'Código HTTP',
        ])
        for registro in queryset.iterator():
            escritor.writerow([
                timezone.localtime(registro.created_at).strftime('%d-%m-%Y %H:%M:%S'),
                _celda_segura(registro.usuario_nombre or 'Sistema'),
                _celda_segura(roles.get(registro.usuario_rol, registro.usuario_rol)),
                _celda_segura(registro.get_accion_display()),
                _celda_segura(registro.entidad),
                _celda_segura(registro.entidad_id),
                _celda_segura(registro.detalle),
                _celda_segura(registro.metodo),
                _celda_segura(registro.ruta),
                _celda_segura(registro.estado_http or ''),
            ])

        registrar_actividad(
            request.user,
            AccionAuditoria.EXPORTAR,
            entidad='Auditoría',
            detalle=f'{total} registros exportados',
            metodo='GET',
            ruta=request.path,
            estado_http=200,
        )
        return respuesta
