from urllib.parse import quote

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from backend.correo import enviar_correo


def enlace_invitacion(usuario):
    uid = quote(urlsafe_base64_encode(force_bytes(usuario.pk)))
    token = quote(default_token_generator.make_token(usuario))
    return f"{settings.FRONTEND_URL}/activar-cuenta?uid={uid}&token={token}"


def enviar_invitacion(usuario):
    perfil = usuario.perfil_supervisor
    empresa = perfil.empresa.nombre if perfil else 'la empresa'
    dias = max(1, settings.PASSWORD_RESET_TIMEOUT // 86400)
    enviar_correo(
        [usuario.email],
        'Activa tu cuenta en la Plataforma de Fiscalización',
        (
            f"Hola {usuario.nombre},\n\n"
            f"El administrador municipal te agregó como supervisor de {empresa}.\n\n"
            "Para activar tu cuenta, crea tu contraseña en el siguiente enlace:\n"
            f"{enlace_invitacion(usuario)}\n\n"
            f"El enlace vence en {dias} días y solo puede usarse una vez. "
            "Si no solicitaste este acceso, ignora este correo."
        ),
        titulo='Activa tu cuenta',
        copia_oculta=False,
    )
