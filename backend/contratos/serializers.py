from django.utils import timezone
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
    empresa_nombre = serializers.CharField(source='empresa.nombre', read_only=True)
    empresa_rut = serializers.SlugRelatedField(
        slug_field='rut',
        queryset=Empresa.objects.all(),
        source='empresa',
    )
    total_ordenes_compra = serializers.IntegerField(source='ordenes_compra.count', read_only=True)
    vigente = serializers.SerializerMethodField()

    class Meta:
        model = Contrato
        fields = [
            'id',
            'codigo',
            'nombre',
            'empresa_id',
            'empresa_nombre',
            'empresa_rut',
            'fecha_inicio',
            'fecha_termino',
            'dias_respuesta_ticket',
            'activo',
            'vigente',
            'total_ordenes_compra',
            'created_at',
        ]

    def get_vigente(self, obj) -> bool:
        hoy = timezone.localdate()
        return obj.activo and obj.fecha_inicio <= hoy <= obj.fecha_termino


class ContratoDetailSerializer(ContratoListSerializer):
    ordenes_compra = OrdenCompraSerializer(many=True, read_only=True)

    class Meta(ContratoListSerializer.Meta):
        fields = ContratoListSerializer.Meta.fields + ['ordenes_compra']

