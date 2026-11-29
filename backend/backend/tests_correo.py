from django.core import mail
from django.test import TestCase, override_settings

from backend.correo import enviar_correo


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
