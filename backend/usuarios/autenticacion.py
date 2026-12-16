from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from .models import Usuario


class AutenticacionJWTSesionUnica(JWTAuthentication):
    """Acepta solo tokens de la sesión activa del usuario."""

    def get_user(self, validated_token):
        usuario = super().get_user(validated_token)
        sid = validated_token.get('sid')
        if not sid:
            raise AuthenticationFailed('sesion-expirada')
        if not usuario.sesion_id or str(usuario.sesion_id) != str(sid):
            raise AuthenticationFailed('sesion-reemplazada')
        return usuario


class RefrescoSesionUnicaSerializer(TokenRefreshSerializer):
    def validate(self, attrs):
        refresh = RefreshToken(attrs['refresh'])
        sid = refresh.get('sid')
        usuario = Usuario.objects.filter(pk=refresh.get('user_id')).only('sesion_id').first()
        if not sid:
            raise AuthenticationFailed('sesion-expirada')
        if not usuario or not usuario.sesion_id or str(usuario.sesion_id) != str(sid):
            raise AuthenticationFailed('sesion-reemplazada')
        return super().validate(attrs)
