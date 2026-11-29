import html
import logging
from email.message import MIMEPart
from pathlib import Path

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.utils import timezone

from configuracion.models import CorreoPendiente

logger = logging.getLogger(__name__)

LOGO_CID = 'logo-municipalidad'
LOGO_PATH = Path(__file__).resolve().parent.parent / 'assets' / 'correo-logo.png'
FIRMA = 'Ilustre Municipalidad de Nacimiento - Plataforma de Fiscalización de Contratos.'


def _linea_html(linea):
    etiqueta, separador, resto = linea.partition(':')
    if separador and resto.startswith(' ') and resto.strip() and len(etiqueta) <= 40:
        return (
            f'<strong style="color:#1c231b;">{html.escape(etiqueta)}:</strong>'
            f'{html.escape(resto)}'
        )
    return html.escape(linea)


def _parrafos_html(texto):
    """Convierte el cuerpo de texto plano en párrafos y viñetas HTML."""
    partes, vinetas = [], []

    def cerrar_vinetas():
        if not vinetas:
            return
        items = ''.join(
            f'<li style="margin:0 0 8px;padding-left:2px;">{_linea_html(vineta)}</li>'
            for vineta in vinetas
        )
        partes.append(
            f'<ul style="margin:0 0 18px;padding-left:20px;color:#373e35;">{items}</ul>'
        )
        vinetas.clear()

    for bloque in texto.split('\n\n'):
        for linea in (linea.strip() for linea in bloque.splitlines()):
            if not linea:
                continue
            if linea.startswith('- '):
                vinetas.append(linea[2:])
            else:
                cerrar_vinetas()
                partes.append(f'<p style="margin:0 0 12px;">{_linea_html(linea)}</p>')
    cerrar_vinetas()
    return ''.join(partes)


def _cuerpo_html(titulo, texto):
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(titulo)}</title>
</head>
<body style="margin:0;padding:0;background:#f2f4ef;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f2f4ef;">
<tr><td align="center" style="padding:24px 12px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;background:#ffffff;border:1px solid #dfe4da;border-radius:12px;overflow:hidden;font-family:'Segoe UI',Roboto,Helvetica,Arial,sans-serif;font-size:15px;line-height:1.6;color:#373e35;">
<tr><td style="height:5px;background:#0e7048;font-size:0;line-height:0;">&nbsp;</td></tr>
<tr><td style="padding:24px 28px 0;">
<img src="cid:{LOGO_CID}" alt="Ilustre Municipalidad de Nacimiento" width="200" style="display:block;width:200px;max-width:100%;height:auto;border:0;">
</td></tr>
<tr><td style="padding:20px 28px 8px;">
<p style="margin:0 0 6px;font-size:11px;font-weight:700;letter-spacing:0.09em;text-transform:uppercase;color:#0e7048;">Plataforma de Fiscalización de Contratos</p>
<h1 style="margin:0 0 20px;font-size:21px;line-height:1.3;color:#1c231b;">{html.escape(titulo)}</h1>
{_parrafos_html(texto)}
</td></tr>
<tr><td style="padding:16px 28px 20px;background:#f7f7f3;border-top:1px solid #dfe4da;font-size:12px;line-height:1.55;color:#5c635a;">
<p style="margin:0 0 4px;">Este mensaje se generó automáticamente; por favor no lo respondas.</p>
<p style="margin:0;">Ilustre Municipalidad de Nacimiento · Plataforma de Fiscalización de Contratos</p>
</td></tr>
</table>
</td></tr>
</table>
</body>
</html>"""


def _enviar(destinatarios, asunto, cuerpo, titulo, copia_oculta):
    mensaje = EmailMultiAlternatives(
        subject=asunto,
        body=f'{cuerpo}\n\n{FIRMA}',
        from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'no-reply@nacimiento.cl'),
        **({'bcc': destinatarios} if copia_oculta else {'to': destinatarios}),
    )
    mensaje.attach_alternative(_cuerpo_html(titulo, cuerpo), 'text/html')
    logo = MIMEPart()
    logo.set_content(LOGO_PATH.read_bytes(), maintype='image', subtype='png')
    logo.add_header('Content-ID', f'<{LOGO_CID}>')
    logo.add_header('Content-Disposition', 'inline', filename='logo-municipalidad.png')
    mensaje.attach(logo)
    mensaje.send(fail_silently=False)


def _enviar_seguro(destinatarios, asunto, cuerpo, titulo, copia_oculta):
    try:
        _enviar(destinatarios, asunto, cuerpo, titulo, copia_oculta)
    except Exception:
        logger.exception('No se pudo enviar el correo de notificación: %s', asunto)


def _envio_directo():
    """Desarrollo y pruebas envían al momento; producción usa la cola persistente."""
    backend = settings.MAILERS.get('default', {}).get('BACKEND', '')
    return settings.DEBUG or 'locmem' in backend or 'console' in backend


def _encolar(destinatarios, asunto, cuerpo, titulo, copia_oculta):
    try:
        CorreoPendiente.objects.create(
            destinatarios=destinatarios,
            asunto=asunto,
            cuerpo=cuerpo,
            titulo=titulo,
            copia_oculta=copia_oculta,
            proximo_intento=timezone.now(),
        )
    except Exception:
        logger.exception('No se pudo encolar el correo de notificación: %s', asunto)


def enviar_correo(
    destinatarios, asunto, cuerpo, *, titulo='Aviso de la plataforma',
    copia_oculta=True,
):
    """Envía en copia oculta por defecto; en desarrollo (DEBUG=1) redirige a EMAIL_REDIRECT_TO."""
    destinatarios = [correo for correo in destinatarios if correo]
    if not destinatarios:
        return
    if settings.DEBUG and getattr(settings, 'EMAIL_REDIRECT_TO', ''):
        destinatarios = [settings.EMAIL_REDIRECT_TO]
    if _envio_directo():
        transaction.on_commit(
            lambda: _enviar_seguro(destinatarios, asunto, cuerpo, titulo, copia_oculta)
        )
        return
    # La cola se guarda en la misma transacción: si la operación se revierte, no se envía.
    _encolar(destinatarios, asunto, cuerpo, titulo, copia_oculta)
