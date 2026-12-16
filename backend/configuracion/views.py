from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from django.db.models.deletion import ProtectedError
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from drf_spectacular.utils import extend_schema

from usuarios.models import Usuario, RolUsuario
from usuarios.rut import normalizar_rut
from usuarios.acceso import es_administrador, es_director
from usuarios.invitaciones import enviar_invitacion
from usuarios.permisos import (
    EsAdministradorMunicipal,
    EsAdministradorODirector,
    LecturaAutenticadaOAdministrador,
)
from tickets.acceso import tickets_visibles
from contratos.models import Empresa
from contratos.serializers import EmpresaSerializer

from .models import Area, Prioridad, ParametroSistema, DestinatarioNotificacion
from .serializers import (
    AreaSerializer,
    PrioridadSerializer,
    DestinatarioNotificacionSerializer,
    ParametroSistemaSerializer,
    AdminUsuarioSerializer,
    ConfiguracionSistemaSerializer,
)
from .servicios import (
    codigo_contrato_automatico,
    plantilla_codigo_contrato,
    dias_anticipacion_contrato,
    dias_anticipacion_ticket,
    dias_maximos_postergacion,
    frecuencia_avisos_contrato_dias,
    frecuencia_avisos_ticket_dias,
    guardar_parametro,
    minutos_edicion_ticket,
    modificacion_fecha_habilitada,
    repetir_avisos_contrato,
    repetir_avisos_ticket,
)

CLAVES_CONFIGURACION = {
    'permitir_modificar_fecha': 'permitir_modificar_fecha',
    'codigo_contrato_automatico': 'CODIGO_CONTRATO_AUTOMATICO',
    'plantilla_codigo_contrato': 'PLANTILLA_CODIGO_CONTRATO',
    'dias_anticipacion_contrato': 'DIAS_ANTICIPACION_CONTRATO',
    'repetir_avisos_contrato': 'REPETIR_AVISOS_CONTRATO',
    'frecuencia_avisos_contrato_dias': 'FRECUENCIA_AVISOS_CONTRATO_DIAS',
    'dias_anticipacion_ticket': 'DIAS_ANTICIPACION_TICKET',
    'repetir_avisos_ticket': 'REPETIR_AVISOS_TICKET',
    'frecuencia_avisos_ticket_dias': 'FRECUENCIA_RECORDATORIO_DIAS',
    'minutos_edicion_ticket': 'MINUTOS_EDICION_TICKET',
    'dias_maximos_postergacion': 'DIAS_MAXIMOS_POSTERGACION',
}

DESCRIPCIONES_CONFIGURACION = {
    'permitir_modificar_fecha': 'Permite modificar la fecha de observación',
    'codigo_contrato_automatico': 'Genera automáticamente el código de los contratos nuevos',
    'plantilla_codigo_contrato': 'Plantilla del código de contrato, con {YYYY} y {SEQ:n}',
    'dias_anticipacion_contrato': 'Días de anticipación para avisar el vencimiento de contratos',
    'repetir_avisos_contrato': 'Repite los avisos de vencimiento de contratos',
    'frecuencia_avisos_contrato_dias': 'Días entre avisos repetidos de vencimiento de contratos',
    'dias_anticipacion_ticket': 'Días hábiles de anticipación para avisar el vencimiento de tickets',
    'repetir_avisos_ticket': 'Repite los avisos de vencimiento de tickets',
    'frecuencia_avisos_ticket_dias': 'Días entre avisos repetidos de vencimiento de tickets',
    'minutos_edicion_ticket': 'Minutos que el creador puede editar un ticket (1 a 30)',
    'dias_maximos_postergacion': 'Días hábiles máximos para postergar un ticket',
}


def estado_configuracion():
    return {
        'permitir_modificar_fecha': modificacion_fecha_habilitada(),
        'codigo_contrato_automatico': codigo_contrato_automatico(),
        'plantilla_codigo_contrato': plantilla_codigo_contrato(),
        'dias_anticipacion_contrato': dias_anticipacion_contrato(),
        'repetir_avisos_contrato': repetir_avisos_contrato(),
        'frecuencia_avisos_contrato_dias': frecuencia_avisos_contrato_dias(),
        'dias_anticipacion_ticket': dias_anticipacion_ticket(),
        'repetir_avisos_ticket': repetir_avisos_ticket(),
        'frecuencia_avisos_ticket_dias': frecuencia_avisos_ticket_dias(),
        'minutos_edicion_ticket': minutos_edicion_ticket(),
        'dias_maximos_postergacion': dias_maximos_postergacion(),
    }


@extend_schema(summary="Configuración general del sistema")
class ConfiguracionSistemaView(APIView):
    permission_classes = [EsAdministradorMunicipal]

    def get(self, request):
        return Response(estado_configuracion())

    def patch(self, request):
        serializer = ConfiguracionSistemaSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        for clave, valor in serializer.validated_data.items():
            guardar_parametro(
                CLAVES_CONFIGURACION[clave],
                valor,
                DESCRIPCIONES_CONFIGURACION[clave],
                usuario=request.user,
            )
        return Response(estado_configuracion())


@extend_schema(summary="Listar y crear áreas municipales")
class AreaListView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = AreaSerializer
    pagination_class = None

    def get_permissions(self):
        if self.request.method not in ('GET', 'HEAD', 'OPTIONS'):
            return [EsAdministradorODirector()]
        return super().get_permissions()

    def get_queryset(self):
        user = self.request.user
        qs = Area.objects.filter(activo=True).order_by('nombre')
        if es_administrador(user) or user.rol == RolUsuario.DIRECTOR:
            return qs
        if user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            return qs.filter(pk__in=tickets_visibles(user).values('area_id'))
        return qs.filter(pk__in=user.ids_areas())


@extend_schema(summary="Detalle, actualización y eliminación de área municipal")
class AreaDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = AreaSerializer
    queryset = Area.objects.all()

    def get_permissions(self):
        if self.request.method not in ('GET', 'HEAD', 'OPTIONS'):
            return [EsAdministradorODirector()]
        return super().get_permissions()

    def get_queryset(self):
        user = self.request.user
        qs = super().get_queryset()
        if es_administrador(user) or es_director(user):
            return qs
        if user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            return qs.filter(pk__in=tickets_visibles(user).values('area_id'), activo=True)
        return qs.filter(pk__in=user.ids_areas(), activo=True)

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
    permission_classes = [EsAdministradorODirector]
    serializer_class = EmpresaSerializer
    pagination_class = None

    def get_queryset(self):
        return Empresa.objects.all().order_by('nombre')


@extend_schema(summary="Admin: Detalle y modificación de empresa por RUT o ID")
class AdminEmpresaDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [EsAdministradorODirector]
    serializer_class = EmpresaSerializer
    queryset = Empresa.objects.all()

    def get_object(self):
        lookup = self.kwargs.get('pk')
        if str(lookup).isdigit():
            return generics.get_object_or_404(Empresa, pk=int(lookup))
        return generics.get_object_or_404(Empresa, rut__iexact=normalizar_rut(lookup))

    def perform_destroy(self, instance):
        try:
            instance.delete()
        except ProtectedError:
            raise ValidationError({
                'detail': 'No se puede eliminar una empresa con tickets u otros registros vinculados.'
            })


@extend_schema(summary="Admin: Listar y crear usuarios")
class AdminUsuariosListView(generics.ListCreateAPIView):
    permission_classes = [EsAdministradorODirector]
    serializer_class = AdminUsuarioSerializer
    pagination_class = None

    def get_queryset(self):
        qs = Usuario.objects.select_related('area', 'perfil_supervisor__empresa').prefetch_related('areas').order_by('nombre')
        if es_director(self.request.user):
            qs = qs.filter(rol=RolUsuario.SUPERVISOR_EMPRESA)
        return qs

    def perform_create(self, serializer):
        if (
            es_director(self.request.user)
            and serializer.validated_data.get('rol') != RolUsuario.SUPERVISOR_EMPRESA
        ):
            raise PermissionDenied('El director solo puede administrar supervisores de empresa.')
        usuario = serializer.save()
        if (
            usuario.rol == RolUsuario.SUPERVISOR_EMPRESA
            and usuario.is_active
            and not usuario.has_usable_password()
        ):
            enviar_invitacion(usuario)


@extend_schema(summary="Admin: Detalle, modificación y eliminación de usuario")
class AdminUsuarioDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [EsAdministradorODirector]
    serializer_class = AdminUsuarioSerializer

    def get_queryset(self):
        qs = Usuario.objects.select_related('area', 'perfil_supervisor__empresa').prefetch_related('areas')
        if es_director(self.request.user):
            qs = qs.filter(rol=RolUsuario.SUPERVISOR_EMPRESA)
        return qs

    def perform_update(self, serializer):
        if serializer.instance.pk == self.request.user.pk:
            rol = serializer.validated_data.get('rol', serializer.instance.rol)
            activo = serializer.validated_data.get(
                'is_active', serializer.instance.is_active,
            )
            if rol != serializer.instance.rol or not activo:
                raise ValidationError({
                    'detail': 'No puedes cambiar tu propio rol ni desactivar tu cuenta.'
                })
        serializer.save()

    def perform_destroy(self, instance):
        if instance.pk == self.request.user.pk:
            raise ValidationError({'detail': 'No puedes eliminar tu propia cuenta.'})
        try:
            instance.delete()
        except ProtectedError:
            raise ValidationError({'detail': 'La cuenta tiene historial asociado y no puede eliminarse. Desactívala para conservar la trazabilidad.'})


@extend_schema(summary="Admin: Reenviar invitación a supervisor")
class AdminUsuarioInvitacionView(APIView):
    permission_classes = [EsAdministradorODirector]

    def post(self, request, pk):
        usuario = Usuario.objects.filter(
            pk=pk, rol=RolUsuario.SUPERVISOR_EMPRESA,
        ).first()
        if not usuario:
            return Response(
                {'detail': 'Supervisor no encontrado.'},
                status=status.HTTP_404_NOT_FOUND,
            )
        if usuario.has_usable_password():
            return Response(
                {'detail': 'La cuenta ya tiene una contraseña.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not usuario.is_active:
            return Response(
                {'detail': 'Activa la cuenta antes de reenviar la invitación.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Cambiar el hash unusable invalida los enlaces anteriores.
        usuario.set_unusable_password()
        usuario.save(update_fields=['password'])
        enviar_invitacion(usuario)
        return Response({'detail': 'Invitación reenviada.'})
