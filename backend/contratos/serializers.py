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
        empresa = attrs.get('empresa') or (self.instance.empresa if self.instance else None)
        activo = attrs.get('activo', self.instance.activo if self.instance else True)
        fecha_inicio = attrs.get('fecha_inicio', self.instance.fecha_inicio if self.instance else None)
        fecha_termino = attrs.get('fecha_termino', self.instance.fecha_termino if self.instance else None)
        supervisor = attrs.get('supervisor', self.instance.supervisor if self.instance else None)

        if fecha_inicio and fecha_termino and fecha_termino < fecha_inicio:
            raise serializers.ValidationError({
                'fecha_termino': 'La fecha de término no puede ser anterior a la de inicio.'
            })

        if supervisor and empresa and supervisor.empresa_id != empresa.id:
            raise serializers.ValidationError({
                'supervisor_id': f'El supervisor {supervisor.usuario.nombre} no pertenece a la empresa seleccionada ({empresa.nombre}).'
            })

        hoy = timezone.localdate()
        es_vigente_nuevo = activo and fecha_inicio and fecha_termino and (fecha_inicio <= hoy <= fecha_termino)

        if es_vigente_nuevo and empresa:
            qs_vigentes = Contrato.objects.filter(
                empresa=empresa,
                activo=True,
                fecha_inicio__lte=hoy,
                fecha_termino__gte=hoy,
            )
            if self.instance and self.instance.pk:
                qs_vigentes = qs_vigentes.exclude(pk=self.instance.pk)

            existente = qs_vigentes.first()
            if existente:
                raise serializers.ValidationError({
                    'empresa': (
                        f"La empresa {empresa.nombre} ya cuenta con un contrato vigente ({existente.codigo}). "
                        f"Cada empresa solo puede tener un único contrato vigente al mismo tiempo."
                    )
                })

        return attrs

