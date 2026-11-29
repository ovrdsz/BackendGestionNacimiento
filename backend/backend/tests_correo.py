from unittest.mock import patch

from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from backend.correo import enviar_correo
from configuracion.models import CorreoPendiente


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class CorreoInstitucionalTestCase(TestCase):
    def enviar(self, cuerpo, titulo='Ticket editado'):
        with self.captureOnCommitCallbacks(execute=True):
            enviar_correo(['destino@test.cl'], 'Asunto', cuerpo, titulo=titulo)

    def test_incluye_html_con_logo_y_version_texto(self):
        self.enviar(
            'Estimado/a,\n\n'
            'El ticket <FIS-2026-0011> fue editado:\n'
            '- Prioridad: Urgente → Alta'
        )
        mensaje = mail.outbox[-1]
        self.assertIn('<FIS-2026-0011>', mensaje.body)
        self.assertIn('Ilustre Municipalidad de Nacimiento - Plataforma', mensaje.body)

        html = next(
            alternativa.content
            for alternativa in mensaje.alternatives
            if alternativa.mimetype == 'text/html'
        )
        self.assertIn('cid:logo-municipalidad', html)
        self.assertIn('&lt;FIS-2026-0011&gt;', html)
        self.assertNotIn('<FIS-2026-0011>', html)
        self.assertIn(
            '<strong style="color:#1c231b;">Prioridad:</strong> Urgente → Alta',
            html,
        )
        self.assertEqual(
            mensaje.attachments[0]['Content-ID'], '<logo-municipalidad>',
        )


@override_settings(MAILERS={
    'default': {'BACKEND': 'django.core.mail.backends.smtp.EmailBackend'},
})
class CorreoPendienteTestCase(TestCase):
    def test_encola_en_produccion_y_el_comando_lo_envia(self):
        from backend.correo import _envio_directo

        self.assertFalse(_envio_directo())
        with self.captureOnCommitCallbacks(execute=True):
            enviar_correo(['destino@test.cl'], 'Asunto', 'Cuerpo del aviso')

        pendiente = CorreoPendiente.objects.get()
        self.assertIsNone(pendiente.enviado_en)
        self.assertIsNotNone(pendiente.proximo_intento)
        self.assertEqual(len(mail.outbox), 0)

        with override_settings(MAILERS={
            'default': {'BACKEND': 'django.core.mail.backends.locmem.EmailBackend'},
        }):
            call_command('enviar_correos_pendientes')

        pendiente.refresh_from_db()
        self.assertIsNotNone(pendiente.enviado_en)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].bcc, ['destino@test.cl'])

    def test_programa_un_reintento_si_el_envio_falla(self):
        CorreoPendiente.objects.create(
            destinatarios=['destino@test.cl'],
            asunto='Asunto',
            cuerpo='Cuerpo',
            proximo_intento=timezone.now(),
        )

        with patch(
            'configuracion.management.commands.enviar_correos_pendientes._enviar',
            side_effect=RuntimeError('SMTP caído'),
        ):
            call_command('enviar_correos_pendientes')

        pendiente = CorreoPendiente.objects.get()
        self.assertEqual(pendiente.intentos, 1)
        self.assertIn('SMTP caído', pendiente.ultimo_error)
        self.assertIsNotNone(pendiente.proximo_intento)
        self.assertIsNone(pendiente.enviado_en)
