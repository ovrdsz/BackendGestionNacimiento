import logging
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from backend.correo import _enviar
from configuracion.models import CorreoPendiente

logger = logging.getLogger(__name__)

MAX_INTENTOS = 5


class Command(BaseCommand):
    help = 'Envía los correos pendientes y reintenta los fallidos.'

    def handle(self, *args, **options):
        ahora = timezone.now()
        CorreoPendiente.objects.filter(
            enviado_en__lt=ahora - timedelta(days=30),
        ).delete()
        pendientes = list(
            CorreoPendiente.objects.filter(
                enviado_en__isnull=True,
                proximo_intento__isnull=False,
                proximo_intento__lte=ahora,
            ).order_by('creado_en')[:50]
        )

        enviados = 0
        for correo in pendientes:
            try:
                _enviar(
                    correo.destinatarios,
                    correo.asunto,
                    correo.cuerpo,
                    correo.titulo,
                    correo.copia_oculta,
                )
            except Exception as error:
                correo.intentos += 1
                correo.ultimo_error = str(error)[:2000]
                correo.proximo_intento = (
                    None
                    if correo.intentos >= MAX_INTENTOS
                    else ahora + timedelta(minutes=min(60, 2 ** correo.intentos))
                )
                correo.save(update_fields=['intentos', 'ultimo_error', 'proximo_intento'])
                logger.exception('No se pudo enviar el correo pendiente %s', correo.pk)
            else:
                correo.enviado_en = ahora
                correo.proximo_intento = None
                correo.ultimo_error = ''
                correo.save(update_fields=['enviado_en', 'proximo_intento', 'ultimo_error'])
                enviados += 1

        self.stdout.write(
            f'Correos pendientes procesados: {len(pendientes)}; enviados: {enviados}.'
        )
