from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from django.db.models.deletion import ProtectedError
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from drf_spectacular.utils import extend_schema

from usuarios.models import Usuario, RolUsuario
from usuarios.acceso import es_administrador
from usuarios.permisos import EsAdministradorMunicipal, LecturaAutenticadaOAdministrador
from tickets.acceso import tickets_visibles
from contratos.models import Empresa
from contratos.serializers import EmpresaSerializer

from .models import Area, Prioridad, Feriado, ParametroSistema, DestinatarioNotificacion
from .serializers import (
    AreaSerializer,
    PrioridadSerializer,
    FeriadoSerializer,
    DestinatarioNotificacionSerializer,
    ParametroSistemaSerializer,
    AdminUsuarioSerializer,
    ConfiguracionSistemaSerializer,
)
from .servicios import modificacion_fecha_habilitada


@extend_schema(summary="Configuración general del sistema")
class ConfiguracionSistemaView(APIView):
    permission_classes = [EsAdministradorMunicipal]

    def get(self, request):
        return Response({'permitir_modificar_fecha': modificacion_fecha_habilitada()})

    def patch(self, request):
        serializer = ConfiguracionSistemaSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        permitir = serializer.validated_data['permitir_modificar_fecha']
        param, _ = ParametroSistema.objects.get_or_create(
            clave='permitir_modificar_fecha',
            defaults={'descripcion': 'Permite modificar la fecha de observación'}
        )
        param.valor = str(permitir)
        param.save()
        return Response({'permitir_modificar_fecha': permitir})


@extend_schema(summary="Listar y crear áreas municipales")
class AreaListView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = AreaSerializer
    pagination_class = None

    def get_permissions(self):
        if self.request.method not in ('GET', 'HEAD', 'OPTIONS'):
            return [EsAdministradorMunicipal()]
        return super().get_permissions()

    def get_queryset(self):
        user = self.request.user
        qs = Area.objects.filter(activo=True).order_by('nombre')
        if es_administrador(user):
            return qs
        if user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            return qs.filter(pk__in=tickets_visibles(user).values('area_id'))
        return qs.filter(pk=user.area_id)


@extend_schema(summary="Detalle, actualización y eliminación de área municipal")
class AreaDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = AreaSerializer
    queryset = Area.objects.all()

    def get_permissions(self):
        if self.request.method not in ('GET', 'HEAD', 'OPTIONS'):
            return [EsAdministradorMunicipal()]
        return super().get_permissions()

    def get_queryset(self):
        user = self.request.user
        qs = super().get_queryset()
        if es_administrador(user):
            return qs
        if user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            return qs.filter(pk__in=tickets_visibles(user).values('area_id'), activo=True)
        return qs.filter(pk=user.area_id, activo=True)

    def perform_destroy(self, instance):
        try:
            instance.delete()
        except ProtectedError:
            raise ValidationError({
                'detail': 'No se puede eliminar un área con usuarios o tickets vinculados.'
            })


@extend_schema(summary="Listar y crear prioridades del sistema")
class PrioridadListView(generics.ListCreateAPIView):
    permission_classes = [LecturaAutenticadaOAdministrador]
    serializer_class = PrioridadSerializer
    pagination_class = None

    def get_queryset(self):
        return Prioridad.objects.filter(activo=True).order_by('orden')


@extend_schema(summary="Detalle, actualización y eliminación de prioridad")
class PrioridadDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [LecturaAutenticadaOAdministrador]
    serializer_class = PrioridadSerializer
    queryset = Prioridad.objects.all()

    def get_queryset(self):
        qs = super().get_queryset()
        return qs if es_administrador(self.request.user) else qs.filter(activo=True)


@extend_schema(summary="Listar y crear feriados legales")
class FeriadoListView(generics.ListCreateAPIView):
    permission_classes = [LecturaAutenticadaOAdministrador]
    serializer_class = FeriadoSerializer
    pagination_class = None

    def get_queryset(self):
        qs = Feriado.objects.all().order_by('fecha')
        return qs if es_administrador(self.request.user) else qs.filter(activo=True)


@extend_schema(summary="Detalle, actualización y eliminación de feriado")
class FeriadoDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [LecturaAutenticadaOAdministrador]
    serializer_class = FeriadoSerializer
    queryset = Feriado.objects.all()

    def get_queryset(self):
        qs = super().get_queryset()
        return qs if es_administrador(self.request.user) else qs.filter(activo=True)


@extend_schema(summary="Listar y crear destinatarios de notificación")
class DestinatarioNotificacionListView(generics.ListCreateAPIView):
    permission_classes = [EsAdministradorMunicipal]
    serializer_class = DestinatarioNotificacionSerializer
    pagination_class = None

    def get_queryset(self):
        return DestinatarioNotificacion.objects.all().order_by('nombre')


@extend_schema(summary="Detalle, actualización y eliminación de destinatario")
class DestinatarioNotificacionDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [EsAdministradorMunicipal]
    serializer_class = DestinatarioNotificacionSerializer
    queryset = DestinatarioNotificacion.objects.all()


@extend_schema(summary="Listar y actualizar parámetros del sistema")
class ParametroSistemaListView(generics.ListAPIView):
    permission_classes = [EsAdministradorMunicipal]
    serializer_class = ParametroSistemaSerializer
    pagination_class = None

    def get_queryset(self):
        return ParametroSistema.objects.all().order_by('clave')


# Vistas de Administración para el Panel Admin del Frontend:
@extend_schema(summary="Admin: Listar y crear empresas")
class AdminEmpresasListView(generics.ListCreateAPIView):
    permission_classes = [EsAdministradorMunicipal]
    serializer_class = EmpresaSerializer
    pagination_class = None

    def get_queryset(self):
        return Empresa.objects.all().order_by('nombre')


@extend_schema(summary="Admin: Detalle y modificación de empresa por RUT o ID")
class AdminEmpresaDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [EsAdministradorMunicipal]
    serializer_class = EmpresaSerializer
    queryset = Empresa.objects.all()

    def get_object(self):
        lookup = self.kwargs.get('pk')
        if str(lookup).isdigit():
            return generics.get_object_or_404(Empresa, pk=int(lookup))
        return generics.get_object_or_404(Empresa, rut__iexact=lookup)


@extend_schema(summary="Admin: Listar y crear usuarios")
class AdminUsuariosListView(generics.ListCreateAPIView):
    permission_classes = [EsAdministradorMunicipal]
    serializer_class = AdminUsuarioSerializer
    pagination_class = None

    def get_queryset(self):
        return Usuario.objects.select_related('area', 'perfil_supervisor__empresa').order_by('nombre')


@extend_schema(summary="Admin: Detalle, modificación y eliminación de usuario")
class AdminUsuarioDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [EsAdministradorMunicipal]
    serializer_class = AdminUsuarioSerializer
    queryset = Usuario.objects.select_related('area', 'perfil_supervisor__empresa')

    def perform_destroy(self, instance):
        try:
            instance.delete()
        except ProtectedError:
            raise ValidationError({'detail': 'La cuenta tiene historial asociado y no puede eliminarse. Desactívala para conservar la trazabilidad.'})
