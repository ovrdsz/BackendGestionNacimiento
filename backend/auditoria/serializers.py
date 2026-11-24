from rest_framework import serializers

from usuarios.models import RolUsuario
from .models import RegistroAuditoria


class RegistroAuditoriaSerializer(serializers.ModelSerializer):
    accion_label = serializers.CharField(source='get_accion_display', read_only=True)
    usuario_rol_label = serializers.SerializerMethodField()

    class Meta:
        model = RegistroAuditoria
        fields = (
            'id',
            'created_at',
            'usuario',
            'usuario_nombre',
            'usuario_rol',
            'usuario_rol_label',
            'accion',
            'accion_label',
            'entidad',
            'entidad_id',
            'detalle',
            'metodo',
            'ruta',
            'estado_http',
        )

    def get_usuario_rol_label(self, obj) -> str:
        return dict(RolUsuario.choices).get(obj.usuario_rol, obj.usuario_rol)
