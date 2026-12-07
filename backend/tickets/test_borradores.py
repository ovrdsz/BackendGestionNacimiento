import os
import uuid
from datetime import timedelta
from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from usuarios.models import RolUsuario, Usuario
from .models import BorradorTicket, FotoBorrador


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
