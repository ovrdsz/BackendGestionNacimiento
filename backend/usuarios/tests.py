from django.test import TestCase
from django.urls import reverse
from rest_framework import status

from usuarios.models import RolUsuario, Usuario


class AuthTests(TestCase):
    def setUp(self):
        self.user = Usuario.objects.create_user(
            email='test@nacimiento.cl',
            password='Password123!',
            nombre='Usuario Test',
            rut='12345678-5',
            rol=RolUsuario.USUARIO_MUNICIPAL,
        )

    def test_login_exitoso(self):
        url = reverse('auth_login')
        response = self.client.post(
            url,
            data={'correo': 'test@nacimiento.cl', 'password': 'Password123!'},
            content_type='application/json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('access', response.data)
        self.assertIn('refresh', response.data)
        self.assertIn('usuario', response.data)
        self.assertEqual(response.data['usuario']['correo'], 'test@nacimiento.cl')
        self.assertEqual(response.data['usuario']['rol'], 'MUNICIPAL')

    def test_login_credenciales_invalidas(self):
        url = reverse('auth_login')
        response = self.client.post(
            url,
            data={'correo': 'test@nacimiento.cl', 'password': 'clave-incorrecta'},
            content_type='application/json',
        )
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertIn('error', response.data)

    def test_login_cuenta_inactiva(self):
        self.user.is_active = False
        self.user.save()
        url = reverse('auth_login')
        response = self.client.post(
            url,
            data={'correo': 'test@nacimiento.cl', 'password': 'Password123!'},
            content_type='application/json',
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn('inactiva', response.data['error'])

