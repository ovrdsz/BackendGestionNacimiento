from urllib.parse import quote

from django.conf import settings
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.utils.encoding import force_bytes
from django.utils.http import base36_to_int, urlsafe_base64_encode

from backend.correo import enviar_correo

VIGENCIA_ENLACE = 3600


class TokenRecuperacion(PasswordResetTokenGenerator):
    """Token de recuperación vigente una hora, sin cambiar PASSWORD_RESET_TIMEOUT
    (la invitación de supervisores mantiene su vigencia en días)."""

    key_salt = 'usuarios.recuperacion'

    def check_token(self, user, token):
        try:
            emitido = base36_to_int(token.split('-', 1)[0])
        except (AttributeError, ValueError):
            return False
        if self._num_seconds(self._now()) - emitido > VIGENCIA_ENLACE:
            return False
        return super().check_token(user, token)


token_recuperacion = TokenRecuperacion()


def enlace_recuperacion(usuario):
    uid = quote(urlsafe_base64_encode(force_bytes(usuario.pk)))
    token = quote(token_recuperacion.make_token(usuario))
    return f"{settings.FRONTEND_URL}/restablecer-contrasena?uid={uid}&token={token}"


def enviar_recuperacion(usuario):
    enviar_correo(
        [usuario.email],
        'Restablece tu contraseña en la Plataforma de Fiscalización',
        (
            f"Hola {usuario.nombre},\n\n"
            "Recibimos una solicitud para restablecer tu contraseña.\n\n"
            "Crea una nueva contraseña en el siguiente enlace:\n"
            f"{enlace_recuperacion(usuario)}\n\n"
            "El enlace vence en 1 hora y solo puede usarse una vez. "
            "Si no solicitaste este cambio, ignora este correo."
        ),
        titulo='Restablece tu contraseña',
    )
