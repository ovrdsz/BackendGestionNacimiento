from rest_framework import serializers
from .models import Area, Prioridad, Feriado, ParametroSistema


class AreaSerializer(serializers.ModelSerializer):
    class Meta:
        model = Area
        fields = ['id', 'nombre', 'descripcion', 'activo']


class PrioridadSerializer(serializers.ModelSerializer):
    label = serializers.CharField(source='nombre', read_only=True)
    valor = serializers.SerializerMethodField()
    dias = serializers.IntegerField(source='dias_habiles', read_only=True)

    class Meta:
        model = Prioridad
        fields = ['id', 'nombre', 'valor', 'label', 'dias', 'dias_habiles', 'orden', 'activo']

    def get_valor(self, obj) -> str:
        return obj.nombre.upper().replace(' ', '_')


class FeriadoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Feriado
        fields = ['id', 'fecha', 'descripcion']


class ParametroSistemaSerializer(serializers.ModelSerializer):
    class Meta:
        model = ParametroSistema
        fields = ['clave', 'valor', 'descripcion', 'updated_at']
