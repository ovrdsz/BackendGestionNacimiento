from rest_framework import serializers
from drf_spectacular.utils import extend_schema_field, OpenApiTypes
from django.utils import timezone
from django.db.models import Prefetch

from configuracion.models import Area, Prioridad
from configuracion.servicios import dias_maximos_postergacion
from contratos.models import Empresa, Supervisor, Contrato
from contratos.serializers import ContratoDetailSerializer, SupervisorSerializer
from usuarios.models import Usuario, RolUsuario
from .models import (
    Ticket,
    TicketActuacion,
    TicketAdjunto,
    EstadoTicket,
    TipoActuacion,
    TipoAdjunto,
    Notificacion,
    TicketEnlaceConsulta,
)
from .servicios import MAX_TEXTO_LARGO, calcular_dias_restantes
from .acceso import puede_participar, puede_editar_ticket, acciones_permitidas
from .archivos import url_archivo_ticket


class FotoTicketSerializer(serializers.ModelSerializer):
  nombre_original = serializers.CharField(source='nombre_archivo')
  tamano = serializers.IntegerField(source='tamano_bytes', default=0)
  archivo = serializers.SerializerMethodField()

  class Meta:
    model = TicketAdjunto
    fields = ['id', 'nombre_original', 'tamano', 'orden', 'archivo']

  def get_archivo(self, obj) -> str:
    if not obj.archivo:
      return ''
    # Ruta relativa: el navegador la resuelve contra el frontend, que proxya
    # /media. Una URL absoluta expondría el host interno (ej. muni-backend).
    return url_archivo_ticket(obj, consulta_publica=self.context.get('consulta_publica', False))


class AdjuntoTicketSerializer(FotoTicketSerializer):
  class Meta(FotoTicketSerializer.Meta):
    fields = FotoTicketSerializer.Meta.fields + ['tipo']


class AutorActuacionSerializer(serializers.Serializer):
  id = serializers.IntegerField()
  nombre = serializers.CharField()
  rut = serializers.CharField(allow_null=True)
  rol = serializers.SerializerMethodField()
  cargo = serializers.SerializerMethodField()
  empresa = serializers.SerializerMethodField()

  def get_rol(self, obj) -> str:
    if obj.rol == RolUsuario.SUPERVISOR_EMPRESA:
      return 'EMPRESA'
    return 'MUNICIPAL'

  def get_cargo(self, obj) -> str:
    if obj.rol == RolUsuario.ADMINISTRADOR:
      return 'ADMINISTRADOR'
    elif obj.rol == RolUsuario.DIRECTOR:
      return 'DIRECTOR'
    elif obj.rol == RolUsuario.USUARIO_MUNICIPAL:
      return 'INSPECTOR'
    return ''

  def get_empresa(self, obj):
    if hasattr(obj, 'empresa_asignada') and obj.empresa_asignada:
      return obj.empresa_asignada.nombre
    return None


class ActuacionSerializer(serializers.ModelSerializer):
  tipo = serializers.SerializerMethodField()
  autor = serializers.SerializerMethodField()
  texto = serializers.CharField(source='contenido', allow_blank=True, default='')
  estado_desde = serializers.CharField(
      source='estado_anterior', allow_blank=True, default=''
  )
  estado_hasta = serializers.CharField(
      source='estado_nuevo', allow_blank=True, default=''
  )
  fecha_creacion = serializers.DateTimeField(source='created_at')
  fotos = serializers.SerializerMethodField()
  adjuntos = serializers.SerializerMethodField()

  class Meta:
    model = TicketActuacion
    fields = [
        'id',
        'tipo',
        'autor',
        'texto',
        'estado_desde',
        'estado_hasta',
        'fecha_creacion',
        'fotos',
        'adjuntos',
    ]

  def get_fotos(self, obj):
    fotos = [
        adjunto for adjunto in obj.adjuntos.all()
        if adjunto.tipo == TipoAdjunto.FOTOGRAFIA
    ]
    return FotoTicketSerializer(fotos, many=True, context=self.context).data

  def get_adjuntos(self, obj):
    adjuntos = [
        adjunto for adjunto in obj.adjuntos.all()
        if adjunto.tipo == TipoAdjunto.DOCUMENTO
    ]
    return AdjuntoTicketSerializer(adjuntos, many=True, context=self.context).data

  def get_tipo(self, obj) -> str:
    mapping = {
        TipoActuacion.CREACION: 'CREACION',
        TipoActuacion.RESPUESTA_EMPRESA: 'RESPUESTA',
        TipoActuacion.COMENTARIO: 'COMENTARIO',
        TipoActuacion.OBSERVACION: 'COMENTARIO',
        TipoActuacion.SOLICITUD_SUBSANACION: 'SOLICITUD_SUBSANACION',
        TipoActuacion.CONFORMIDAD: 'CONFORMIDAD',
        TipoActuacion.CIERRE: 'CIERRE',
        TipoActuacion.REAPERTURA: 'REAPERTURA',
        TipoActuacion.EDICION: 'EDICION',
        TipoActuacion.VENCIMIENTO: 'VENCIMIENTO',
    }
    return mapping.get(obj.tipo, obj.tipo.upper())

  @extend_schema_field(AutorActuacionSerializer)
  def get_autor(self, obj):
    if not obj.usuario:
      return None
    autor = AutorActuacionSerializer(obj.usuario, context=self.context).data
    if obj.tipo == TipoActuacion.RESPUESTA_EMPRESA:
      autor.update(rol='EMPRESA', cargo='', empresa=obj.ticket.empresa.nombre)
    return autor


class ActuacionRecienteSerializer(ActuacionSerializer):
  ticket = serializers.SerializerMethodField()

  class Meta(ActuacionSerializer.Meta):
    fields = ActuacionSerializer.Meta.fields + ['ticket']

  @extend_schema_field(OpenApiTypes.OBJECT)
  def get_ticket(self, obj):
    return {
        'codigo': obj.ticket.codigo,
        'estado': obj.ticket.estado,
    }


class EmpresaResumenSerializer(serializers.Serializer):
  rut = serializers.CharField()
  nombre = serializers.CharField()


class UsuarioResumenSerializer(serializers.Serializer):
  id = serializers.IntegerField()
  nombre = serializers.CharField()
  rut = serializers.CharField(allow_null=True)


class TicketListSerializer(serializers.ModelSerializer):
  supervisores_empresa = SupervisorSerializer(source='empresa.supervisores_activos', many=True, read_only=True)
  respondido_por = serializers.SerializerMethodField()
  prioridad = serializers.SerializerMethodField()
  empresa = serializers.SerializerMethodField()
  contrato = serializers.SerializerMethodField()
  area = serializers.CharField(source='area.nombre')
  supervisor = serializers.SerializerMethodField()
  creador = serializers.SerializerMethodField()
  responsable = serializers.SerializerMethodField()
  plazo_dias = serializers.IntegerField(source='plazo_dias_habiles')
  coordenadas = serializers.CharField(
      source='coordenadas_texto', default='', read_only=True
  )
  referencia = serializers.CharField(
      source='referencia_ubicacion', default='', read_only=True
  )

  class Meta:
    model = Ticket
    fields = [
        'id',
        'codigo',
        'numero',
        'anio',
        'estado',
        'prioridad',
        'empresa',
        'contrato',
        'area',
        'supervisor',
        'supervisores_empresa',
        'respondido_por',
        'fecha_observacion',
        'descripcion',
        'plazo_dias',
        'fecha_vencimiento',
        'fecha_vencimiento_original',
        'fecha_creacion',
        'fecha_cierre',
        'direccion',
        'sector',
        'referencia',
        'coordenadas',
        'creador',
        'responsable',
    ]

  def get_prioridad(self, obj) -> str:
    # "Normal" -> "NORMAL", "Muy alta" -> "MUY_ALTA"
    return obj.prioridad.nombre.upper().replace(' ', '_')

  def get_empresa(self, obj):
    return {
        'rut': obj.empresa.rut,
        'nombre': obj.empresa.nombre,
    }

  def get_contrato(self, obj) -> str:
    return obj.contrato.codigo if obj.contrato else ''

  def get_supervisor(self, obj):
    sup_user = obj.supervisor.usuario if obj.supervisor else None
    return {
        'id': sup_user.id if sup_user else (obj.supervisor.id if obj.supervisor else 0),
        'nombre': sup_user.nombre if sup_user else 'Sin referencia individual',
        'rut': sup_user.rut if sup_user else None,
    }

  @extend_schema_field(UsuarioResumenSerializer(many=True))
  def get_respondido_por(self, obj) -> list[dict]:
    respuestas = obj.actuaciones.filter(tipo=TipoActuacion.RESPUESTA_EMPRESA)
    return list(Usuario.objects.filter(pk__in=respuestas.values('usuario_id')).order_by('nombre', 'pk').values('id', 'nombre', 'rut'))

  def get_creador(self, obj):
    return {
        'id': obj.creado_por.id,
        'nombre': obj.creado_por.nombre,
        'rut': obj.creado_por.rut,
    }

  def get_responsable(self, obj):
    usuario = obj.responsable or obj.creado_por
    return {
        'id': usuario.id,
        'nombre': usuario.nombre,
        'rut': usuario.rut,
    }


class TicketDetailSerializer(TicketListSerializer):
  puede_participar = serializers.SerializerMethodField()
  puede_editar = serializers.SerializerMethodField()
  acciones_permitidas = serializers.SerializerMethodField()
  contrato_detalle = serializers.SerializerMethodField()
  fotos = serializers.SerializerMethodField()
  adjuntos = serializers.SerializerMethodField()
  actuaciones = serializers.SerializerMethodField()
  dias_maximos_postergacion = serializers.SerializerMethodField()

  class Meta(TicketListSerializer.Meta):
    fields = TicketListSerializer.Meta.fields + [
        'puede_participar',
        'puede_editar',
        'acciones_permitidas',
        'contrato_detalle',
        'fotos',
        'adjuntos',
        'actuaciones',
        'dias_maximos_postergacion',
    ]

  def get_dias_maximos_postergacion(self, obj) -> int:
    if '_dias_maximos_postergacion' not in self.context:
      self.context['_dias_maximos_postergacion'] = dias_maximos_postergacion()
    return self.context['_dias_maximos_postergacion']

  def get_puede_participar(self, obj) -> bool:
    request = self.context.get('request')
    return bool(request and request.user.is_authenticated and puede_participar(request.user, obj))

  def get_puede_editar(self, obj) -> bool:
    request = self.context.get('request')
    if not request or not request.user.is_authenticated or self.context.get('consulta_publica'):
      return False
    return puede_editar_ticket(request.user, obj)

  def get_acciones_permitidas(self, obj) -> list[str]:
    request = self.context.get('request')
    if not request or not request.user.is_authenticated or self.context.get('consulta_publica'):
      return []
    return acciones_permitidas(request.user, obj)

  def get_contrato_detalle(self, obj):
    if not obj.contrato:
      return None
    return ContratoDetailSerializer(obj.contrato).data

  def get_fotos(self, obj):
    fotos = [
        adjunto for adjunto in obj.adjuntos.all()
        if adjunto.tipo == TipoAdjunto.FOTOGRAFIA
    ]
    return FotoTicketSerializer(fotos, many=True, context=self.context).data

  def get_adjuntos(self, obj):
    adjuntos = [
        adjunto for adjunto in obj.adjuntos.all()
        if adjunto.tipo == TipoAdjunto.DOCUMENTO
    ]
    return AdjuntoTicketSerializer(adjuntos, many=True, context=self.context).data

  def get_actuaciones(self, obj):
    actuaciones = obj.actuaciones.all().order_by('created_at')
    return ActuacionSerializer(
        actuaciones, many=True, context=self.context
    ).data


class CrearTicketSerializer(serializers.Serializer):
  empresa_rut = serializers.CharField(required=False)
  empresa_id = serializers.IntegerField(required=False)
  contrato = serializers.CharField(required=False, allow_blank=True)
  contrato_id = serializers.IntegerField(required=False)
  area = serializers.CharField(required=False)
  area_id = serializers.IntegerField(required=False)
  responsable_id = serializers.IntegerField(required=False, allow_null=True)
  prioridad = serializers.CharField()
  fecha_observacion = serializers.CharField()
  descripcion = serializers.CharField(max_length=MAX_TEXTO_LARGO)
  direccion = serializers.CharField(max_length=250)
  sector = serializers.CharField(required=False, allow_blank=True, default='', max_length=150)
  referencia = serializers.CharField(required=False, allow_blank=True, default='', max_length=250)
  latitud = serializers.DecimalField(max_digits=10, decimal_places=7, required=False, allow_null=True)
  longitud = serializers.DecimalField(max_digits=10, decimal_places=7, required=False, allow_null=True)
  es_borrador = serializers.BooleanField(required=False, default=False)


class EditarTicketSerializer(CrearTicketSerializer):
    pass


class RegistrarActuacionRequestSerializer(serializers.Serializer):
  tipo = serializers.CharField(required=False, help_text="RESPUESTA, COMENTARIO, SOLICITUD_SUBSANACION, etc.")
  texto = serializers.CharField(required=False, allow_blank=True, default='', max_length=MAX_TEXTO_LARGO)
  fotos = serializers.ListField(child=serializers.FileField(), required=False)
  dias_postergacion = serializers.IntegerField(required=False, allow_null=True)


class ComentarioAccionRequestSerializer(serializers.Serializer):
  texto = serializers.CharField(required=False, allow_blank=True, default='', max_length=MAX_TEXTO_LARGO)
  comment = serializers.CharField(required=False, allow_blank=True, default='', max_length=MAX_TEXTO_LARGO)
  fotos = serializers.ListField(child=serializers.FileField(), required=False)


class ReabrirRequestSerializer(serializers.Serializer):
  texto = serializers.CharField(required=False, allow_blank=True, default='', max_length=MAX_TEXTO_LARGO)
  reason = serializers.CharField(required=False, allow_blank=True, default='', max_length=MAX_TEXTO_LARGO)


class EnlaceConsultaResponseSerializer(serializers.Serializer):
  token = serializers.CharField()


class NotificacionSerializer(serializers.ModelSerializer):
  tipo = serializers.SerializerMethodField()
  fecha_creacion = serializers.DateTimeField(source='created_at')
  ticket = serializers.SerializerMethodField()
  contrato = serializers.SerializerMethodField()

  class Meta:
    model = Notificacion
    fields = ['id', 'tipo', 'texto', 'leida', 'fecha_creacion', 'ticket', 'contrato']

  def get_tipo(self, obj) -> str:
    mapping = {
        TipoActuacion.CREACION: 'CREACION',
        TipoActuacion.RESPUESTA_EMPRESA: 'RESPUESTA',
        TipoActuacion.COMENTARIO: 'COMENTARIO',
        TipoActuacion.OBSERVACION: 'COMENTARIO',
        TipoActuacion.SOLICITUD_SUBSANACION: 'SOLICITUD_SUBSANACION',
        TipoActuacion.CONFORMIDAD: 'CONFORMIDAD',
        TipoActuacion.CIERRE: 'CIERRE',
        TipoActuacion.REAPERTURA: 'REAPERTURA',
        TipoActuacion.EDICION: 'EDICION',
        TipoActuacion.VENCIMIENTO: 'VENCIMIENTO',
        TipoActuacion.RECORDATORIO: 'VENCIMIENTO',
        TipoActuacion.ACTUALIZACION_CONTRATO: 'ACTUALIZACION_CONTRATO',
        TipoActuacion.POR_VENCER_CONTRATO: 'POR_VENCER_CONTRATO',
        TipoActuacion.VENCIMIENTO_CONTRATO: 'VENCIMIENTO_CONTRATO',
    }
    return mapping.get(obj.tipo, 'COMENTARIO')

  @extend_schema_field(OpenApiTypes.OBJECT)
  def get_ticket(self, obj):
    if not obj.ticket_id:
      return None
    return {
        'codigo': obj.ticket.codigo,
        'estado': obj.ticket.estado,
    }

  @extend_schema_field(OpenApiTypes.OBJECT)
  def get_contrato(self, obj):
    if not obj.contrato_id:
      return None
    return {
        'codigo': obj.contrato.codigo,
        'nombre': obj.contrato.nombre,
    }


class MarcarNotificacionesRequestSerializer(serializers.Serializer):
  ids = serializers.ListField(child=serializers.IntegerField(), required=False)


from .models import BorradorTicket, FotoBorrador, AdjuntoBorrador


class FotoBorradorSerializer(serializers.ModelSerializer):
    class Meta:
        model = FotoBorrador
        fields = ['id', 'nombre_original', 'tamano', 'orden', 'archivo']


class AdjuntoBorradorSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdjuntoBorrador
        fields = ['id', 'nombre_original', 'tamano', 'tipo', 'orden', 'archivo']


class BorradorSerializer(serializers.ModelSerializer):
    fotos = FotoBorradorSerializer(many=True, read_only=True)
    adjuntos = AdjuntoBorradorSerializer(many=True, read_only=True)
    fecha_actualizacion = serializers.DateTimeField(source='updated_at', read_only=True)

    class Meta:
        model = BorradorTicket
        fields = ['id', 'datos', 'version', 'fecha_actualizacion', 'fotos', 'adjuntos']
