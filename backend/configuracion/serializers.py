from uuid import uuid4

from django.db import transaction
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from rest_framework.validators import UniqueValidator
from contratos.models import Empresa, Supervisor
from usuarios.models import RolUsuario, Usuario, validar_areas_usuario
from usuarios.rut import normalizar_rut
from usuarios.serializers import AreaResumenSerializer, EmpresaResumenSerializer
from .models import Area, Prioridad, ParametroSistema, DestinatarioNotificacion
from .servicios import dias_plazo_mayor


class ConfiguracionSistemaSerializer(serializers.Serializer):
    permitir_modificar_fecha = serializers.BooleanField(required=False)
    codigo_contrato_automatico = serializers.BooleanField(required=False)
    plantilla_codigo_contrato = serializers.CharField(max_length=50, required=False)
    dias_anticipacion_contrato = serializers.IntegerField(min_value=1, max_value=365, required=False)
    repetir_avisos_contrato = serializers.BooleanField(required=False)
    frecuencia_avisos_contrato_dias = serializers.IntegerField(min_value=1, max_value=365, required=False)
    dias_anticipacion_ticket = serializers.IntegerField(min_value=1, max_value=365, required=False)
    repetir_avisos_ticket = serializers.BooleanField(required=False)
    frecuencia_avisos_ticket_dias = serializers.IntegerField(min_value=1, max_value=365, required=False)
    minutos_edicion_ticket = serializers.IntegerField(min_value=1, max_value=30, required=False)
    dias_maximos_postergacion = serializers.IntegerField(min_value=1, required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError('Envía al menos un parámetro de configuración.')

        if 'dias_maximos_postergacion' in attrs:
            maximo = dias_plazo_mayor()
            if attrs['dias_maximos_postergacion'] > maximo:
                raise serializers.ValidationError({
                    'dias_maximos_postergacion': (
                        f'El máximo no puede superar el plazo más largo '
                        f'({maximo} días hábiles).'
                    )
                })
        return attrs

    def validate_plantilla_codigo_contrato(self, value):
        from contratos.servicios import validar_plantilla_codigo

        try:
            validar_plantilla_codigo(value)
        except ValueError as error:
            raise serializers.ValidationError(str(error)) from error
        return value


class AreaSerializer(serializers.ModelSerializer):
    activa = serializers.BooleanField(source='activo', default=True)
    descripcion = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=1000
    )

    class Meta:
        model = Area
        fields = ['id', 'nombre', 'descripcion', 'activo', 'activa']


class PrioridadSerializer(serializers.ModelSerializer):
    dias_habiles = serializers.IntegerField(
        min_value=1,
        error_messages={'min_value': 'El plazo debe ser de al menos 1 día hábil.'},
    )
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


class DestinatarioNotificacionSerializer(serializers.ModelSerializer):
    area_id = serializers.PrimaryKeyRelatedField(
        source='area',
        queryset=Area.objects.all(),
        required=False,
        allow_null=True,
    )
    empresa_rut = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
        allow_null=True,
        max_length=12,
    )
    area = AreaResumenSerializer(read_only=True, allow_null=True)
    empresa = EmpresaResumenSerializer(read_only=True, allow_null=True)

    class Meta:
        model = DestinatarioNotificacion
        fields = [
            'id', 'nombre', 'correo', 'area_id', 'empresa_rut',
            'area', 'empresa', 'activo',
        ]

    def validate(self, attrs):
        area = attrs.get('area', self.instance.area if self.instance else None)
        if 'empresa_rut' in attrs:
            rut = attrs.get('empresa_rut')
        elif self.instance and self.instance.empresa:
            rut = self.instance.empresa.rut
        else:
            rut = None
        rut = normalizar_rut(rut) if rut and str(rut).strip() else ''
        empresa = Empresa.objects.filter(rut__iexact=rut).first() if rut else None
        if rut and not empresa:
            raise serializers.ValidationError({
                'empresa_rut': 'Selecciona una empresa válida.'
            })
        if bool(area) == bool(empresa):
            raise serializers.ValidationError({
                'area_id': 'Selecciona un área o una empresa, pero no ambas.'
            })
        attrs['empresa'] = empresa
        attrs.pop('empresa_rut', None)
        return attrs


class AdminUsuarioSerializer(serializers.ModelSerializer):
    correo = serializers.EmailField(
        source='email',
        max_length=150,
        validators=[UniqueValidator(queryset=Usuario.objects.all())],
    )
    rut = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=12,
    )
    rol = serializers.ChoiceField(choices=['MUNICIPAL', 'EMPRESA'])
    cargo = serializers.CharField(write_only=True, required=False, allow_blank=True)
    empresa_rut = serializers.CharField(write_only=True, required=False, allow_blank=True)
    empresa = serializers.SerializerMethodField()
    area_id = serializers.PrimaryKeyRelatedField(
        source='area',
        queryset=Area.objects.all(),
        required=False,
        allow_null=True,
    )
    areas_ids = serializers.PrimaryKeyRelatedField(
        source='areas',
        queryset=Area.objects.filter(activo=True),
        many=True,
        required=False,
    )
    area = AreaResumenSerializer(read_only=True, allow_null=True)
    areas = AreaResumenSerializer(many=True, read_only=True)
    password = serializers.CharField(
        write_only=True, required=False, min_length=8, max_length=128
    )
    invitacion_pendiente = serializers.SerializerMethodField()

    ROLES_POR_CARGO = {
        'ADMINISTRADOR': RolUsuario.ADMINISTRADOR,
        'DIRECTOR': RolUsuario.DIRECTOR,
        'INSPECTOR': RolUsuario.USUARIO_MUNICIPAL,
    }
    CARGOS_POR_ROL = {
        RolUsuario.ADMINISTRADOR: 'ADMINISTRADOR',
        RolUsuario.DIRECTOR: 'DIRECTOR',
        RolUsuario.USUARIO_MUNICIPAL: 'INSPECTOR',
    }

    class Meta:
        model = Usuario
        fields = [
            'id', 'nombre', 'correo', 'rut', 'rol', 'cargo', 'empresa',
            'empresa_rut', 'is_active', 'password', 'puede_reabrir',
            'puede_modificar_contratos',
            'area_id', 'areas_ids', 'area', 'areas', 'invitacion_pendiente',
        ]

    def validate_rut(self, value):
        if not value or not str(value).strip():
            return None
        rut = normalizar_rut(value)
        qs = Usuario.objects.filter(rut=rut)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError('Este RUT ya está registrado.')
        if Empresa.objects.filter(rut=rut).exists():
            raise serializers.ValidationError(
                'Este RUT ya está registrado como empresa.'
            )
        return rut

    def validate(self, attrs):
        rol_frontend = attrs.get('rol')
        rol_actual = getattr(self.instance, 'rol', None)
        if rol_frontend is None and self.instance:
            rol_frontend = (
                'EMPRESA'
                if rol_actual == RolUsuario.SUPERVISOR_EMPRESA
                else 'MUNICIPAL'
            )

        es_empresa_actual = rol_actual == RolUsuario.SUPERVISOR_EMPRESA
        es_empresa_nuevo = rol_frontend == 'EMPRESA'
        if self.instance and es_empresa_actual != es_empresa_nuevo:
            raise serializers.ValidationError({
                'rol': 'No se puede cambiar el tipo de cuenta desde este formulario.'
            })

        if es_empresa_nuevo:
            empresa_rut = attrs.get('empresa_rut')
            if not empresa_rut and self.instance:
                perfil = Supervisor.objects.select_related('empresa').filter(
                    usuario=self.instance
                ).first()
                empresa_rut = perfil.empresa.rut if perfil else ''
            empresa = Empresa.objects.filter(rut__iexact=empresa_rut or '').first()
            if not empresa or not empresa.activo:
                raise serializers.ValidationError({
                    'empresa_rut': 'Selecciona una empresa activa válida.'
                })
            attrs['rol'] = RolUsuario.SUPERVISOR_EMPRESA
            attrs['empresa_admin'] = empresa
        else:
            cargo = attrs.get('cargo')
            if not cargo and self.instance:
                cargo = self.CARGOS_POR_ROL.get(rol_actual)
            rol = self.ROLES_POR_CARGO.get(cargo)
            if not rol:
                raise serializers.ValidationError({
                    'cargo': 'Selecciona un cargo municipal válido.'
                })
            attrs['rol'] = rol

        rut = attrs.get('rut', self.instance.rut if self.instance else None)
        if attrs['rol'] != RolUsuario.SUPERVISOR_EMPRESA and not str(rut or '').strip():
            raise serializers.ValidationError({
                'rut': 'El RUT es obligatorio para usuarios municipales.'
            })

        areas = attrs.get('areas')
        if areas is None:
            if 'area' in attrs:
                areas = [attrs['area']] if attrs['area'] else []
            elif self.instance:
                areas = list(self.instance.areas.all())
                if self.instance.area_id and self.instance.area not in areas:
                    areas.append(self.instance.area)
            else:
                areas = []
        try:
            validar_areas_usuario(attrs['rol'], areas)
        except DjangoValidationError as error:
            mensaje = error.message_dict['area']
            raise serializers.ValidationError({'area_id': mensaje, 'areas_ids': mensaje})

        attrs['areas'] = areas
        attrs['area'] = areas[0] if areas else None
        if attrs['rol'] == RolUsuario.SUPERVISOR_EMPRESA:
            attrs['puede_modificar_contratos'] = False
        attrs.pop('cargo', None)
        attrs.pop('empresa_rut', None)
        if (
            self.instance is None
            and attrs['rol'] != RolUsuario.SUPERVISOR_EMPRESA
            and not attrs.get('password')
        ):
            raise serializers.ValidationError({
                'password': 'La contraseña inicial es obligatoria.'
            })
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        empresa = validated_data.pop('empresa_admin', None)
        areas = validated_data.pop('areas', [])
        password = validated_data.pop('password', None)
        usuario = Usuario.objects.create_user(password=password, **validated_data)
        usuario.areas.set(areas)
        if empresa:
            Supervisor.objects.create(usuario=usuario, empresa=empresa)
        return usuario

    @transaction.atomic
    def update(self, instance, validated_data):
        empresa = validated_data.pop('empresa_admin', None)
        areas = validated_data.pop('areas', None)
        password = validated_data.pop('password', None)
        for campo, valor in validated_data.items():
            setattr(instance, campo, valor)
        if password:
            instance.set_password(password)
            instance.sesion_id = uuid4()
        instance.save()
        if areas is not None:
            instance.areas.set(areas)
        if instance.rol == RolUsuario.SUPERVISOR_EMPRESA and empresa:
            perfil, _ = Supervisor.objects.update_or_create(
                usuario=instance,
                defaults={'empresa': empresa},
            )
            instance.perfil_supervisor = perfil
        return instance

    def get_empresa(self, obj):
        try:
            empresa = obj.perfil_supervisor.empresa
        except Supervisor.DoesNotExist:
            return None
        return {
            'rut': empresa.rut,
            'nombre': empresa.nombre,
            'activo': empresa.activo,
        }

    def get_invitacion_pendiente(self, obj):
        return obj.rol == RolUsuario.SUPERVISOR_EMPRESA and not obj.has_usable_password()

    def to_representation(self, instance):
        data = super().to_representation(instance)
        es_empresa = instance.rol == RolUsuario.SUPERVISOR_EMPRESA
        data['rol'] = 'EMPRESA' if es_empresa else 'MUNICIPAL'
        data['cargo'] = self.CARGOS_POR_ROL.get(instance.rol, '')
        return data


class ParametroSistemaSerializer(serializers.ModelSerializer):
    class Meta:
        model = ParametroSistema
        fields = ['clave', 'valor', 'descripcion', 'updated_at']
