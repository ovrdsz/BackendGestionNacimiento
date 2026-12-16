import os
import uuid
from datetime import timedelta
from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from usuarios.models import RolUsuario, Usuario
from .models import BorradorTicket, FotoBorrador, AdjuntoBorrador


class LimiteBorradoresTests(APITestCase):
    def setUp(self):
        self.usuario = Usuario.objects.create_user(
            email='autor@test.cl', nombre='Autor', rol=RolUsuario.USUARIO_MUNICIPAL,
        )
        self.otro = Usuario.objects.create_user(
            email='otro@test.cl', nombre='Otro', rol=RolUsuario.USUARIO_MUNICIPAL,
        )

    def _crear(self, usuario, descripcion):
        self.client.force_authenticate(usuario)
        respuesta = self.client.post(
            '/api/borradores/', {'datos': {'descripcion': descripcion}}, format='json',
        )
        self.assertEqual(respuesta.status_code, 201)
        return respuesta.data['id']

    def test_sexto_borrador_reemplaza_el_mas_antiguo_y_borra_sus_archivos(self):
        with TemporaryDirectory() as directorio, override_settings(MEDIA_ROOT=directorio):
            antiguos = [self._crear(self.usuario, f'Borrador {i}') for i in range(5)]
            for posicion, pk in enumerate(antiguos):
                BorradorTicket.objects.filter(pk=pk).update(
                    updated_at=timezone.now() - timedelta(minutes=10 - posicion),
                )

            viejo = BorradorTicket.objects.get(pk=antiguos[0])
            foto = FotoBorrador.objects.create(
                borrador=viejo, nombre_original='foto.png', tamano=4,
                archivo=SimpleUploadedFile('foto.png', b'foto'),
            )
            ruta_foto = foto.archivo.path
            ajeno = self._crear(self.otro, 'Borrador ajeno')

            nuevo = self._crear(self.usuario, 'Sexto borrador')

            ids = set(BorradorTicket.objects.filter(usuario=self.usuario).values_list('id', flat=True))
            self.assertEqual(len(ids), 5)
            self.assertNotIn(uuid.UUID(antiguos[0]), ids)
            self.assertIn(uuid.UUID(nuevo), ids)
            self.assertFalse(os.path.exists(ruta_foto))
            self.assertTrue(BorradorTicket.objects.filter(pk=ajeno).exists())

    def test_patch_con_version_obsoleta_devuelve_conflicto_sin_pisar(self):
        self.client.force_authenticate(self.usuario)
        borrador_id = self._crear(self.usuario, 'Original')
        primera = self.client.patch(
            f'/api/borradores/{borrador_id}/',
            {'version': 1, 'datos': {'descripcion': 'Primera'}},
            format='json',
        )
        self.assertEqual(primera.status_code, 200)
        self.assertEqual(primera.data['version'], 2)

        obsoleta = self.client.patch(
            f'/api/borradores/{borrador_id}/',
            {'version': 1, 'datos': {'descripcion': 'Pisada'}},
            format='json',
        )
        self.assertEqual(obsoleta.status_code, 409)
        self.assertEqual(
            BorradorTicket.objects.get(pk=borrador_id).datos['descripcion'],
            'Primera',
        )

    def test_carga_valida_formato_cantidad_y_elimina_archivos_huerfanos(self):
        foto_valida = b'\x89PNG\r\n\x1a\nfoto'
        with TemporaryDirectory() as directorio, override_settings(MEDIA_ROOT=directorio):
            borrador_id = self._crear(self.usuario, 'Con archivos')
            self.client.force_authenticate(self.usuario)
            invalida = self.client.post(
                f'/api/borradores/{borrador_id}/fotos/',
                {'archivo': SimpleUploadedFile('falsa.png', b'no es imagen', content_type='image/png')},
                format='multipart',
            )
            self.assertEqual(invalida.status_code, 400)

            subidas = []
            for indice in range(5):
                respuesta = self.client.post(
                    f'/api/borradores/{borrador_id}/fotos/',
                    {'archivo': SimpleUploadedFile(f'foto{indice}.png', foto_valida, content_type='image/png')},
                    format='multipart',
                )
                self.assertEqual(respuesta.status_code, 201)
                subidas.append(respuesta.data['id'])
            sexta = self.client.post(
                f'/api/borradores/{borrador_id}/fotos/',
                {'archivo': SimpleUploadedFile('extra.png', foto_valida, content_type='image/png')},
                format='multipart',
            )
            self.assertEqual(sexta.status_code, 400)

            foto = FotoBorrador.objects.get(pk=subidas[0])
            ruta_foto = foto.archivo.path
            self.assertTrue(os.path.exists(ruta_foto))
            self.assertEqual(self.client.delete(
                f'/api/borradores/{borrador_id}/fotos/{subidas[0]}/',
            ).status_code, 204)
            self.assertFalse(os.path.exists(ruta_foto))

            documento = self.client.post(
                f'/api/borradores/{borrador_id}/adjuntos/',
                {'archivo': SimpleUploadedFile('informe.pdf', b'%PDF-1.4\ncontenido', content_type='application/pdf')},
                format='multipart',
            )
            self.assertEqual(documento.status_code, 201)
            adjunto = AdjuntoBorrador.objects.get(pk=documento.data['id'])
            ruta_adjunto = adjunto.archivo.path
            self.assertTrue(os.path.exists(ruta_adjunto))
            self.assertEqual(self.client.delete(f'/api/borradores/{borrador_id}/').status_code, 204)
            self.assertFalse(os.path.exists(ruta_adjunto))
