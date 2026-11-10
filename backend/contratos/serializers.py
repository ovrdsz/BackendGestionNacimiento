from django.utils import timezone
from copy import copy
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers
from .models import Empresa, Supervisor, Contrato, OrdenCompra, EstadoOrdenCompra


class EmpresaSerializer(serializers.ModelSerializer):
    class Meta:
        model = Empresa
        fields = [
            'id',
            'rut',
            'nombre',
            'email_contacto',
            'telefono',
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


class ContratoListSerializer(serializers.ModelSerializer):
    activo = serializers.BooleanField(required=False, default=True)
    empresa_nombre = serializers.CharField(source='empresa.nombre', read_only=True)
    empresa_rut = serializers.SlugRelatedField(
        slug_field='rut',
        queryset=Empresa.objects.all(),
        source='empresa',
    )
    supervisor_id = serializers.PrimaryKeyRelatedField(
        queryset=Supervisor.objects.all(),
        source='supervisor',
        required=False,
        allow_null=True,
    )
    supervisor_nombre = serializers.CharField(source='supervisor.usuario.nombre', read_only=True, allow_null=True)
    supervisor_rut = serializers.CharField(source='supervisor.usuario.rut', read_only=True, allow_null=True)
    total_ordenes_compra = serializers.IntegerField(source='ordenes_compra.count', read_only=True)
    vigente = serializers.SerializerMethodField()
    estado_vigencia = serializers.SerializerMethodField()

    class Meta:
        model = Contrato
        fields = [
            'id',
            'codigo',
            'nombre',
            'empresa_id',
            'empresa_nombre',
            'empresa_rut',
            'supervisor_id',
            'supervisor_nombre',
            'supervisor_rut',
            'fecha_inicio',
            'fecha_termino',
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

    class Meta(ContratoListSerializer.Meta):
        fields = ContratoListSerializer.Meta.fields + ['ordenes_compra']

    def to_internal_value(self, data):
        data = data.copy() if hasattr(data, 'copy') else dict(data)
        if 'supervisor_rut' in data and not data.get('supervisor_id') and not data.get('supervisor'):
            rut = data.get('supervisor_rut')
            sup = Supervisor.objects.filter(usuario__rut__iexact=rut).first()
            if sup:
                data['supervisor_id'] = sup.id
        return super().to_internal_value(data)

    def validate(self, attrs):
        candidato = copy(self.instance) if self.instance else Contrato()
        for campo, valor in attrs.items():
            setattr(candidato, campo, valor)
        try:
            candidato.clean()
        except DjangoValidationError as error:
            errores = error.message_dict
            if 'supervisor' in errores:
                errores['supervisor_id'] = errores.pop('supervisor')
            raise serializers.ValidationError(errores) from error
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        Empresa.objects.select_for_update().get(pk=validated_data['empresa'].pk)
        self.validate(validated_data)
        return super().create(validated_data)

    @transaction.atomic
    def update(self, instance, validated_data):
        Empresa.objects.select_for_update().get(pk=instance.empresa_id)
        self.instance = Contrato.objects.select_for_update().get(pk=instance.pk)
        self.validate(validated_data)
        return super().update(self.instance, validated_data)
