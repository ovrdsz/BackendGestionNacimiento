from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import RolUsuario, Usuario


class EmpresaResumenSerializer(serializers.Serializer):
    rut = serializers.CharField()
    nombre = serializers.CharField()


class AreaResumenSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    nombre = serializers.CharField()
    activa = serializers.BooleanField(source='activo')


class UsuarioSerializer(serializers.ModelSerializer):
    correo = serializers.EmailField(source='email', read_only=True)
    rol_frontend = serializers.SerializerMethodField()
    cargo = serializers.SerializerMethodField()
    empresa = serializers.SerializerMethodField()
    area_id = serializers.IntegerField(read_only=True, allow_null=True)
    area = AreaResumenSerializer(read_only=True, allow_null=True)
    areas = AreaResumenSerializer(many=True, read_only=True)

    class Meta:
        model = Usuario
        fields = [
            'id',
            'nombre',
            'correo',
            'rut',
            'rol',
            'rol_frontend',
            'cargo',
            'puede_dar_conformidad',
            'puede_reabrir',
            'puede_modificar_contratos',
            'empresa',
            'area_id',
            'area',
            'areas',
            'is_active',
        ]

    @extend_schema_field(serializers.ChoiceField(choices=['MUNICIPAL', 'EMPRESA']))
    def get_rol_frontend(self, obj) -> str:
        if obj.rol == RolUsuario.SUPERVISOR_EMPRESA:
            return 'EMPRESA'
        return 'MUNICIPAL'

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_cargo(self, obj):
        if obj.rol == RolUsuario.ADMINISTRADOR:
            return 'ADMINISTRADOR'
        elif obj.rol == RolUsuario.DIRECTOR:
            return 'DIRECTOR'
        elif obj.rol == RolUsuario.USUARIO_MUNICIPAL:
            return 'INSPECTOR'
        return None

    @extend_schema_field(EmpresaResumenSerializer)
    def get_empresa(self, obj):
        if hasattr(obj, 'perfil_supervisor') and obj.perfil_supervisor.empresa:
            return {
                'rut': obj.perfil_supervisor.empresa.rut,
                'nombre': obj.perfil_supervisor.empresa.nombre,
            }
        return None


class LoginSerializer(serializers.Serializer):
    correo = serializers.EmailField(required=True, max_length=150)
    password = serializers.CharField(
        required=True, write_only=True, max_length=128
    )


class RecuperarPasswordSerializer(serializers.Serializer):
    correo = serializers.EmailField(required=True, max_length=150)


class ActivarCuentaSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True, min_length=8, max_length=128)
    password_confirm = serializers.CharField(write_only=True, max_length=128)

    def validate(self, attrs):
        if attrs['password'] != attrs['password_confirm']:
            raise serializers.ValidationError({
                'password_confirm': 'Las contraseñas no coinciden.',
            })
        return attrs
