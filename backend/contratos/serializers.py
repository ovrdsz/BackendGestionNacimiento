from django.utils import timezone
from copy import copy
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers
from usuarios.models import Usuario
from usuarios.rut import normalizar_rut
from .models import Empresa, Supervisor, Contrato, OrdenCompra, EstadoOrdenCompra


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
    supervisores_empresa = SupervisorSerializer(source='empresa.supervisores_activos', many=True, read_only=True)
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
            'supervisores_empresa',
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

    def validate(self, attrs):
        candidato = copy(self.instance) if self.instance else Contrato()
        for campo, valor in attrs.items():
            setattr(candidato, campo, valor)
        try:
            candidato.clean()
        except DjangoValidationError as error:
            errores = error.message_dict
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
