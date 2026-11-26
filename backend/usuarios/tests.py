from django.test import TestCase
from django.core.exceptions import ValidationError
from django.urls import reverse
from rest_framework import status

from usuarios.models import RolUsuario, Usuario
from configuracion.models import Area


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
        self.user.area = Area.objects.create(nombre='Obras Municipales')
        self.user.save()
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
        self.assertEqual(response.data['usuario']['area_id'], self.user.area_id)
        self.assertEqual(response.data['usuario']['area']['nombre'], 'Obras Municipales')

    def test_cuenta_existente_sin_area_puede_iniciar_sesion(self):
        response = self.client.post(reverse('auth_login'), {
            'correo': self.user.email, 'password': 'Password123!',
        }, content_type='application/json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsNone(response.data['usuario']['area'])

    def test_perfil_incluye_area_actualizada(self):
        from rest_framework.test import APIClient

        self.user.area = Area.objects.create(nombre='Tránsito')
        self.user.save()
        client = APIClient()
        client.force_authenticate(user=self.user)
        response = client.get(reverse('auth_me'))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['area_id'], self.user.area_id)

    def test_validacion_modelo_exige_area_municipal(self):
        with self.assertRaises(ValidationError) as error:
            self.user.full_clean()
        self.assertIn('area', error.exception.message_dict)
        self.user.area = Area.objects.create(nombre='Obras Municipales')
        self.user.full_clean()

    def test_lista_inspectores_con_sus_areas(self):
        from rest_framework.test import APIClient

        obras = Area.objects.create(nombre='Obras Municipales')
        transito = Area.objects.create(nombre='Tránsito')
        self.user.areas.set([obras, transito])
        client = APIClient()
        client.force_authenticate(user=self.user)

        response = client.get(reverse('auth_inspectores'))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]['id'], self.user.id)
        self.assertEqual(
            set(response.data[0]['areas']),
            {'Obras Municipales', 'Tránsito'},
        )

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


class PanelTecnicoTests(TestCase):
    def test_director_staff_no_puede_administrar_cuentas_en_django_admin(self):
        from django.contrib import admin
        from django.test import RequestFactory

        from usuarios.admin import UsuarioAdmin

        director = Usuario.objects.create_user(
            email='director@test.cl',
            password='password123',
            nombre='Directora',
            rol=RolUsuario.DIRECTOR,
            is_staff=True,
        )
        request = RequestFactory().get('/admin/')
        request.user = director
        modelo = UsuarioAdmin(Usuario, admin.site)

        self.assertFalse(modelo.has_view_permission(request))
        self.assertFalse(modelo.has_change_permission(request, director))

    def test_administrador_si_puede_administrar_cuentas_en_django_admin(self):
        from django.contrib import admin
        from django.test import RequestFactory

        from usuarios.admin import UsuarioAdmin

        administrador = Usuario.objects.create_user(
            email='administrador@test.cl',
            password='password123',
            nombre='Administrador',
            rol=RolUsuario.ADMINISTRADOR,
            is_staff=True,
            is_superuser=True,
        )
        request = RequestFactory().get('/admin/')
        request.user = administrador
        modelo = UsuarioAdmin(Usuario, admin.site)

        self.assertTrue(modelo.has_view_permission(request))
        self.assertTrue(modelo.has_change_permission(request, administrador))

