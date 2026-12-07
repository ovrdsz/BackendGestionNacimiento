from django.utils import timezone
from copy import copy
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers
from configuracion.servicios import codigo_contrato_automatico
from usuarios.models import Usuario
from usuarios.rut import normalizar_rut
from .servicios import generar_codigo_contrato
from .models import (
    Empresa,
    Supervisor,
    Contrato,
    HistorialMontoContrato,
    OrdenCompra,
    EstadoOrdenCompra,
)


class EmpresaSerializer(serializers.ModelSerializer):
    def validate_rut(self, value):
        rut = normalizar_rut(value)
        qs = Empresa.objects.filter(rut=rut)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("Este RUT ya está registrado.")
        if Usuario.objects.filter(rut=rut).exists():
            raise serializers.ValidationError(
                "Este RUT ya está registrado como usuario."
            )
        return rut

    class Meta:
        model = Empresa
        fields = [
            'id',
            'rut',
            'nombre',
            'email_contacto',
            'telefono',
            'direccion_comercial',
            'direccion_base',
            'contacto_administrador_nombre',
            'contacto_administrador_correo',
            'contacto_administrador_telefono',
            'contacto_supervisor_nombre',
            'contacto_supervisor_correo',
            'contacto_supervisor_telefono',
            'activo',
            'created_at',
            'updated_at',
        ]


class SupervisorSerializer(serializers.ModelSerializer):
    nombre = serializers.CharField(source='usuario.nombre', read_only=True)
    rut = serializers.CharField(source='usuario.rut', read_only=True)
    correo = serializers.EmailField(source='usuario.email', read_only=True)
    empresa_nombre = serializers.CharField(source='empresa.nombre', read_only=True)
    empresa_rut = serializers.CharField(source='empresa.rut', read_only=True)

    class Meta:
        model = Supervisor
        fields = [
            'id',
            'usuario_id',
            'nombre',
            'rut',
            'correo',
            'empresa_id',
            'empresa_nombre',
            'empresa_rut',
            'area_id',
            'telefono',
            'activo',
        ]


class OrdenCompraSerializer(serializers.ModelSerializer):
    monto_formateado = serializers.SerializerMethodField()

    class Meta:
        model = OrdenCompra
        fields = [
            'id',
            'contrato_id',
            'codigo',
            'monto',
            'monto_formateado',
            'fecha',
            'estado',
            'created_at',
        ]

    def get_monto_formateado(self, obj) -> str:
        return f"${obj.monto:,.0f}".replace(',', '.')


class HistorialMontoContratoSerializer(serializers.ModelSerializer):
    usuario = serializers.SerializerMethodField()

    class Meta:
        model = HistorialMontoContrato
        fields = ['id', 'monto_anterior', 'monto_nuevo', 'motivo', 'usuario', 'creado_en']

    def get_usuario(self, obj) -> str:
        return obj.usuario.nombre if obj.usuario else 'Sistema'


class ContratoListSerializer(serializers.ModelSerializer):
    activo = serializers.BooleanField(required=False, default=True)
    empresa_nombre = serializers.CharField(source='empresa.nombre', read_only=True)
    empresa_rut = serializers.SlugRelatedField(
        slug_field='rut',
        queryset=Empresa.objects.all(),
        source='empresa',
    )
    supervisores_empresa = SupervisorSerializer(source='empresa.supervisores_activos', many=True, read_only=True)
    total_ordenes_compra = serializers.IntegerField(source='ordenes_compra.count', read_only=True)
    vigente = serializers.SerializerMethodField()
    estado_vigencia = serializers.SerializerMethodField()

    class Meta:
        model = Contrato
        fields = [
            'id',
            'codigo',
            'id_licitacion',
            'nombre',
            'empresa_id',
            'empresa_nombre',
            'empresa_rut',
            'supervisores_empresa',
            'fecha_inicio',
            'fecha_termino',
            'monto_actual',
            'dias_respuesta_ticket',
            'activo',
            'vigente',
            'estado_vigencia',
            'total_ordenes_compra',
            'created_at',
        ]

    def get_vigente(self, obj) -> bool:
        hoy = timezone.localdate()
        return obj.activo and obj.fecha_inicio <= hoy <= obj.fecha_termino

    def get_estado_vigencia(self, obj) -> str:
        if obj.activo and obj.fecha_inicio > timezone.localdate():
            return 'PENDIENTE'
        return "VIGENTE" if self.get_vigente(obj) else "TERMINADO"


class ContratoDetailSerializer(ContratoListSerializer):
    ordenes_compra = OrdenCompraSerializer(many=True, read_only=True)
    historial_montos = HistorialMontoContratoSerializer(many=True, read_only=True)
    motivo_monto = serializers.CharField(
        write_only=True, required=False, allow_blank=True, max_length=300,
    )

    class Meta(ContratoListSerializer.Meta):
        fields = ContratoListSerializer.Meta.fields + [
            'ordenes_compra',
            'historial_montos',
            'motivo_monto',
        ]
        extra_kwargs = {'codigo': {'required': False, 'allow_blank': True}}

    def validate(self, attrs):
        if self.instance is None:
            if codigo_contrato_automatico():
                attrs.pop('codigo', None)
            elif not (attrs.get('codigo') or '').strip():
                raise serializers.ValidationError({
                    'codigo': 'Indica el código del contrato.'
                })

        candidato = copy(self.instance) if self.instance else Contrato()
        for campo, valor in attrs.items():
            if campo != 'motivo_monto':
                setattr(candidato, campo, valor)
        try:
            candidato.clean()
        except DjangoValidationError as error:
            errores = error.message_dict
            raise serializers.ValidationError(errores) from error

        if self.instance and 'monto_actual' in attrs:
            if (
                attrs['monto_actual'] != self.instance.monto_actual
                and not (attrs.get('motivo_monto') or '').strip()
            ):
                raise serializers.ValidationError({
                    'motivo_monto': 'Indica el motivo del cambio de monto.'
                })
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        validated_data.pop('motivo_monto', None)
        Empresa.objects.select_for_update().get(pk=validated_data['empresa'].pk)
        self.validate(validated_data)
        if codigo_contrato_automatico():
            validated_data['codigo'] = generar_codigo_contrato()
        return super().create(validated_data)

    @transaction.atomic
    def update(self, instance, validated_data):
        motivo = (validated_data.get('motivo_monto', '') or '').strip()
        Empresa.objects.select_for_update().get(pk=instance.empresa_id)
        self.instance = Contrato.objects.select_for_update().get(pk=instance.pk)
        self.validate(validated_data)
        validated_data.pop('motivo_monto', None)
        monto_anterior = self.instance.monto_actual
        contrato = super().update(self.instance, validated_data)
        if contrato.monto_actual != monto_anterior:
            request = self.context.get('request')
            usuario = getattr(request, 'user', None)
            HistorialMontoContrato.objects.create(
                contrato=contrato,
                monto_anterior=monto_anterior,
                monto_nuevo=contrato.monto_actual,
                motivo=motivo,
                usuario=usuario if usuario and usuario.is_authenticated else None,
            )
        return contrato
