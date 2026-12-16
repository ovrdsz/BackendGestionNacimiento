from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework import status

from contratos.models import Empresa, Supervisor
from usuarios.models import RolUsuario, Usuario
from usuarios.recuperacion import token_recuperacion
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

    def test_nuevo_login_invalida_sesion_anterior(self):
        primera = self.client.post(
            reverse('auth_login'),
            {'correo': self.user.email, 'password': 'Password123!'},
            content_type='application/json',
        )
        segunda = self.client.post(
            reverse('auth_login'),
            {'correo': self.user.email, 'password': 'Password123!'},
            content_type='application/json',
        )

        viejo = self.client.get(
            reverse('auth_me'),
            HTTP_AUTHORIZATION=f"Bearer {primera.data['access']}",
        )
        self.assertEqual(viejo.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(viejo.data['detail'], 'sesion-reemplazada')

        refresco_viejo = self.client.post(
            reverse('auth_refresh'),
            {'refresh': primera.data['refresh']},
            content_type='application/json',
        )
        self.assertEqual(refresco_viejo.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(refresco_viejo.data['detail'], 'sesion-reemplazada')

        vigente = self.client.get(
            reverse('auth_me'),
            HTTP_AUTHORIZATION=f"Bearer {segunda.data['access']}",
        )
        self.assertEqual(vigente.status_code, status.HTTP_200_OK)

        refresco_vigente = self.client.post(
            reverse('auth_refresh'),
            {'refresh': segunda.data['refresh']},
            content_type='application/json',
        )
        self.assertEqual(refresco_vigente.status_code, status.HTTP_200_OK)
        self.assertIn('access', refresco_vigente.data)

    def test_logout_invalida_tokens_activos(self):
        login = self.client.post(
            reverse('auth_login'),
            {'correo': self.user.email, 'password': 'Password123!'},
            content_type='application/json',
        )
        access = login.data['access']
        refresh = login.data['refresh']
        cierre = self.client.post(
            reverse('auth_logout'),
            HTTP_AUTHORIZATION=f'Bearer {access}',
        )
        self.assertEqual(cierre.status_code, status.HTTP_200_OK)
        me = self.client.get(
            reverse('auth_me'),
            HTTP_AUTHORIZATION=f'Bearer {access}',
        )
        self.assertEqual(me.status_code, status.HTTP_401_UNAUTHORIZED)
        refresco = self.client.post(
            reverse('auth_refresh'),
            {'refresh': refresh},
            content_type='application/json',
        )
        self.assertEqual(refresco.status_code, status.HTTP_401_UNAUTHORIZED)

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

    def test_bloquea_login_tras_intentos_fallidos(self):
        url = reverse('auth_login')
        for _ in range(5):
            response = self.client.post(
                url,
                data={'correo': self.user.email, 'password': 'clave-incorrecta'},
                content_type='application/json',
            )
            self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

        response = self.client.post(
            url,
            data={'correo': self.user.email, 'password': 'Password123!'},
            content_type='application/json',
        )

        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertIn('Demasiados intentos', response.data['error'])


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


class InvitacionSupervisorTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(
            rut='76123456-7', nombre='Constructora Test SpA',
        )
        self.supervisor = Usuario.objects.create_user(
            email='supervisor@test.cl',
            nombre='Supervisor Test',
            rol=RolUsuario.SUPERVISOR_EMPRESA,
        )
        Supervisor.objects.create(usuario=self.supervisor, empresa=self.empresa)

    def url(self, token=None):
        return reverse('auth_invitacion', kwargs={
            'uidb64': urlsafe_base64_encode(force_bytes(self.supervisor.pk)),
            'token': token or default_token_generator.make_token(self.supervisor),
        })

    def test_enlace_valido_muestra_el_nombre_del_supervisor(self):
        response = self.client.get(self.url())

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['nombre'], 'Supervisor Test')

    def test_crea_password_y_el_enlace_queda_inutilizable(self):
        response = self.client.post(
            self.url(),
            {'password': 'Password123!', 'password_confirm': 'Password123!'},
            content_type='application/json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.supervisor.refresh_from_db()
        self.assertTrue(self.supervisor.check_password('Password123!'))

        response = self.client.get(self.url())
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_rechaza_confirmacion_distinta(self):
        response = self.client.post(
            self.url(),
            {'password': 'Password123!', 'password_confirm': 'OtraClave123!'},
            content_type='application/json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.supervisor.refresh_from_db()
        self.assertFalse(self.supervisor.has_usable_password())

    def test_rechaza_password_numerica(self):
        response = self.client.post(
            self.url(),
            {'password': '12345678', 'password_confirm': '12345678'},
            content_type='application/json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.supervisor.refresh_from_db()
        self.assertFalse(self.supervisor.has_usable_password())

    def test_rechaza_token_invalido_y_cuenta_inactiva(self):
        response = self.client.get(self.url(token='token-invalido'))
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        self.supervisor.is_active = False
        self.supervisor.save(update_fields=['is_active'])
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class RecuperacionPasswordTests(TestCase):
    def setUp(self):
        cache.clear()
        self.usuario = Usuario.objects.create_user(
            email='inspector@test.cl',
            password='Password123!',
            nombre='Inspector Test',
            rol=RolUsuario.USUARIO_MUNICIPAL,
        )

    def url(self, token=None):
        return reverse('auth_recuperar', kwargs={
            'uidb64': urlsafe_base64_encode(force_bytes(self.usuario.pk)),
            'token': token or token_recuperacion.make_token(self.usuario),
        })

    def solicitar(self, correo='inspector@test.cl'):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(
                reverse('auth_recuperar_solicitar'),
                {'correo': correo},
                content_type='application/json',
            )

    def test_envia_enlace_vigente_por_una_hora(self):
        response = self.solicitar()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('restablecer-contrasena?uid=', mail.outbox[0].body)
        self.assertIn('vence en 1 hora', mail.outbox[0].body)

    def test_correo_desconocido_responde_igual_sin_enviar(self):
        response = self.solicitar(correo='desconocido@test.cl')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('Si el correo está registrado', response.data['detail'])
        self.assertEqual(len(mail.outbox), 0)

    def test_no_reenvia_dentro_del_cooldown(self):
        self.solicitar()
        self.solicitar()

        self.assertEqual(len(mail.outbox), 1)

    def test_cuenta_sin_password_o_inactiva_no_recibe_enlace(self):
        self.usuario.set_unusable_password()
        self.usuario.save(update_fields=['password'])
        self.solicitar()

        self.usuario.set_password('Password123!')
        self.usuario.is_active = False
        self.usuario.save(update_fields=['password', 'is_active'])
        cache.clear()
        self.solicitar()

        self.assertEqual(len(mail.outbox), 0)

    def test_enlace_valido_muestra_el_nombre(self):
        response = self.client.get(self.url())

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['nombre'], 'Inspector Test')

    def test_enlace_vence_pasada_una_hora(self):
        emitido = token_recuperacion._num_seconds(token_recuperacion._now()) - 3601
        token = token_recuperacion._make_token_with_timestamp(
            self.usuario, emitido, token_recuperacion.secret,
        )

        response = self.client.get(self.url(token))

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_no_acepta_token_de_invitacion(self):
        token = default_token_generator.make_token(self.usuario)

        response = self.client.get(self.url(token))

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_restablece_password_y_el_enlace_queda_inutilizable(self):
        token = token_recuperacion.make_token(self.usuario)
        response = self.client.post(
            self.url(token),
            {'password': 'NuevaClave123!', 'password_confirm': 'NuevaClave123!'},
            content_type='application/json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.usuario.refresh_from_db()
        self.assertTrue(self.usuario.check_password('NuevaClave123!'))
        self.assertEqual(
            self.client.get(self.url(token)).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

    def test_restablecer_password_invalida_la_sesion_activa(self):
        login = self.client.post(
            reverse('auth_login'),
            {'correo': self.usuario.email, 'password': 'Password123!'},
            content_type='application/json',
        )
        self.assertEqual(login.status_code, status.HTTP_200_OK)
        token = token_recuperacion.make_token(self.usuario)
        response = self.client.post(
            self.url(token),
            {'password': 'NuevaClave123!', 'password_confirm': 'NuevaClave123!'},
            content_type='application/json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        refresco = self.client.post(
            reverse('auth_refresh'),
            {'refresh': login.data['refresh']},
            content_type='application/json',
        )
        self.assertEqual(refresco.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_rechaza_password_numerica(self):
        token = token_recuperacion.make_token(self.usuario)
        response = self.client.post(
            self.url(token),
            {'password': '12345678', 'password_confirm': '12345678'},
            content_type='application/json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.usuario.refresh_from_db()
        self.assertTrue(self.usuario.check_password('Password123!'))

