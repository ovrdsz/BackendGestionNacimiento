from rest_framework import serializers
from .models import Area, Prioridad, Feriado, ParametroSistema, DestinatarioNotificacion


class AreaSerializer(serializers.ModelSerializer):
    activa = serializers.BooleanField(source='activo', default=True)

    class Meta:
        model = Area
        fields = ['id', 'nombre', 'descripcion', 'activo', 'activa']


class PrioridadSerializer(serializers.ModelSerializer):
    label = serializers.CharField(source='nombre', read_only=True)
    valor = serializers.SerializerMethodField()
    codigo = serializers.SerializerMethodField()
    dias = serializers.IntegerField(source='dias_habiles', read_only=True)
    activa = serializers.BooleanField(source='activo', default=True)

    class Meta:
        model = Prioridad
        fields = ['id', 'codigo', 'nombre', 'valor', 'label', 'dias', 'dias_habiles', 'orden', 'activo', 'activa']

    def get_valor(self, obj) -> str:
        return obj.nombre.upper().replace(' ', '_')

    def get_codigo(self, obj) -> str:
        return obj.nombre.upper().replace(' ', '_')


class FeriadoSerializer(serializers.ModelSerializer):
    nombre = serializers.CharField(source='descripcion', default='', allow_blank=True)
    activo = serializers.BooleanField(default=True)
    irrenunciable = serializers.BooleanField(default=False)

    class Meta:
        model = Feriado
        fields = ['id', 'fecha', 'nombre', 'descripcion', 'activo', 'irrenunciable']


class DestinatarioNotificacionSerializer(serializers.ModelSerializer):
    class Meta:
        model = DestinatarioNotificacion
        fields = ['id', 'nombre', 'correo', 'activo']


class ParametroSistemaSerializer(serializers.ModelSerializer):
    class Meta:
        model = ParametroSistema
        fields = ['clave', 'valor', 'descripcion', 'updated_at']
