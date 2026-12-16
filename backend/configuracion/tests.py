import os
import tempfile
from io import StringIO

from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework import status
from rest_framework.test import APITestCase

from configuracion.models import Area, DestinatarioNotificacion, ParametroSistema, Prioridad
from contratos.models import Contrato, Empresa, Supervisor
from tickets.models import (
    BorradorTicket,
    EstadoTicket,
    Ticket,
    TicketActuacion,
    TipoActuacion,
)
from usuarios.models import RolUsuario, Usuario


class AdminUsuariosAPITestCase(APITestCase):
    def setUp(self):
        self.admin = Usuario.objects.create_user(
            email='admin@test.cl',
            password='password123',
            nombre='Administradora',
            rol=RolUsuario.ADMINISTRADOR,
        )
        self.empresa = Empresa.objects.create(
            rut='76123456-7',
            nombre='Constructora Test SpA',
        )
        self.otra_empresa = Empresa.objects.create(
            rut='77987654-3',
            nombre='Servicios Test Ltda.',
        )
        self.area = Area.objects.create(nombre='Obras Municipales')
        self.client.force_authenticate(user=self.admin)

    def test_listado_usa_roles_y_empresa_del_frontend(self):
        inspector = Usuario.objects.create_user(
            email='inspector@test.cl',
            password='password123',
            nombre='Inspectora',
            rol=RolUsuario.USUARIO_MUNICIPAL,
            area=self.area,
        )
        supervisor = Usuario.objects.create_user(
            email='supervisor@test.cl',
            password='password123',
            nombre='Supervisor',
            rol=RolUsuario.SUPERVISOR_EMPRESA,
        )
        Supervisor.objects.create(usuario=supervisor, empresa=self.empresa)

        response = self.client.get('/api/configuracion/admin/usuarios/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        usuarios = {usuario['correo']: usuario for usuario in response.data}
        self.assertEqual(usuarios['inspector@test.cl']['rol'], 'MUNICIPAL')
        self.assertEqual(usuarios['inspector@test.cl']['cargo'], 'INSPECTOR')
        self.assertEqual(usuarios['inspector@test.cl']['area_id'], self.area.id)
        self.assertEqual(usuarios['inspector@test.cl']['area'], {
            'id': self.area.id, 'nombre': self.area.nombre, 'activa': True,
        })
        self.assertIsNone(usuarios['supervisor@test.cl']['area'])
        self.assertEqual(
            usuarios['supervisor@test.cl']['empresa'],
            {
                'rut': self.empresa.rut,
                'nombre': self.empresa.nombre,
                'activo': True,
            },
        )
        self.assertEqual(usuarios['supervisor@test.cl']['rol'], 'EMPRESA')

    def test_crea_usuario_municipal_con_campos_del_frontend(self):
        response = self.client.post(
            '/api/configuracion/admin/usuarios/',
            {
                'nombre': 'Inspector Nuevo',
                'correo': 'nuevo@test.cl',
                'rut': '12345678-5',
                'rol': 'MUNICIPAL',
                'cargo': 'INSPECTOR',
                'area_id': self.area.id,
                'password': 'password123',
                'is_active': True,
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        usuario = Usuario.objects.get(email='nuevo@test.cl')
        self.assertEqual(usuario.rol, RolUsuario.USUARIO_MUNICIPAL)
        self.assertEqual(usuario.area, self.area)
        self.assertTrue(usuario.check_password('password123'))
        self.assertEqual(response.data['rol'], 'MUNICIPAL')
        self.assertEqual(response.data['cargo'], 'INSPECTOR')

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
    def test_crea_supervisor_sin_password_y_envia_invitacion(self):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                '/api/configuracion/admin/usuarios/',
                {
                    'nombre': 'Supervisor Invitado',
                    'correo': 'invitado@test.cl',
                    'rol': 'EMPRESA',
                    'empresa_rut': self.empresa.rut,
                    'is_active': True,
                },
                format='json',
            )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        usuario = Usuario.objects.get(email='invitado@test.cl')
        self.assertFalse(usuario.has_usable_password())
        self.assertTrue(response.data['invitacion_pendiente'])
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['invitado@test.cl'])
        self.assertIn('/activar-cuenta?uid=', mail.outbox[0].body)

    def test_exige_password_a_usuario_municipal(self):
        response = self.client.post(
            '/api/configuracion/admin/usuarios/',
            {
                'nombre': 'Inspector sin clave',
                'correo': 'sin-clave@test.cl',
                'rut': '12345678-5',
                'rol': 'MUNICIPAL',
                'cargo': 'INSPECTOR',
                'area_id': self.area.id,
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('password', response.data)
        self.assertFalse(Usuario.objects.filter(email='sin-clave@test.cl').exists())

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
    def test_reenvia_invitacion_e_invalida_el_enlace_anterior(self):
        supervisor = Usuario.objects.create_user(
            email='pendiente@test.cl',
            nombre='Supervisor Pendiente',
            rol=RolUsuario.SUPERVISOR_EMPRESA,
        )
        Supervisor.objects.create(usuario=supervisor, empresa=self.empresa)
        token_anterior = default_token_generator.make_token(supervisor)

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                f'/api/configuracion/admin/usuarios/{supervisor.pk}/invitacion/',
                format='json',
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        supervisor.refresh_from_db()
        self.assertFalse(
            default_token_generator.check_token(supervisor, token_anterior)
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('/activar-cuenta?uid=', mail.outbox[0].body)

    def test_normaliza_rut_de_usuario_al_crear(self):
        response = self.client.post(
            '/api/configuracion/admin/usuarios/',
            {
                'nombre': 'Inspector Normalizado', 'correo': 'normalizado@test.cl',
                'rut': '12345678-5', 'rol': 'MUNICIPAL', 'cargo': 'INSPECTOR',
                'area_id': self.area.id, 'password': 'password123',
            },
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            Usuario.objects.get(email='normalizado@test.cl').rut, '12.345.678-5',
        )

    def test_rechaza_usuario_con_rut_duplicado_en_distinto_formato(self):
        Usuario.objects.create_user(
            email='rut-existente@test.cl', password='password123',
            nombre='RUT Existente', rut='12.345.678-5',
            rol=RolUsuario.USUARIO_MUNICIPAL, area=self.area,
        )
        response = self.client.post(
            '/api/configuracion/admin/usuarios/',
            {
                'nombre': 'Duplicado', 'correo': 'duplicado@test.cl',
                'rut': '12345678-5', 'rol': 'MUNICIPAL', 'cargo': 'INSPECTOR',
                'area_id': self.area.id, 'password': 'password123',
            },
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('rut', response.data)
        self.assertEqual(Usuario.objects.filter(rut='12.345.678-5').count(), 1)

    def test_rechaza_usuario_con_rut_de_una_empresa(self):
        response = self.client.post(
            '/api/configuracion/admin/usuarios/',
            {
                'nombre': 'Supervisor con RUT de empresa',
                'correo': 'sup-rut-empresa@test.cl',
                'rut': self.empresa.rut, 'rol': 'EMPRESA',
                'empresa_rut': self.empresa.rut, 'password': 'password123',
            },
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('rut', response.data)
        self.assertFalse(
            Usuario.objects.filter(email='sup-rut-empresa@test.cl').exists()
        )

    def test_administra_atribucion_de_reapertura_de_inspectores(self):
        datos = {
            'nombre': 'Inspector Reabre',
            'correo': 'reabre@test.cl',
            'rut': '12345678-5',
            'rol': 'MUNICIPAL',
            'cargo': 'INSPECTOR',
            'area_id': self.area.id,
            'password': 'password123',
        }
        response = self.client.post(
            '/api/configuracion/admin/usuarios/', datos, format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertFalse(response.data['puede_reabrir'])

        usuario = Usuario.objects.get(email='reabre@test.cl')
        response = self.client.patch(
            f'/api/configuracion/admin/usuarios/{usuario.id}/',
            {'puede_reabrir': True}, format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['puede_reabrir'])
        usuario.refresh_from_db()
        self.assertTrue(usuario.puede_reabrir)

    def test_crea_y_actualiza_inspector_con_varias_areas(self):
        otra = Area.objects.create(nombre='Tránsito')
        response = self.client.post(
            '/api/configuracion/admin/usuarios/',
            {
                'nombre': 'Inspector Multi', 'correo': 'multi@test.cl',
                'rut': '12345678-5', 'rol': 'MUNICIPAL', 'cargo': 'INSPECTOR',
                'areas_ids': [self.area.id, otra.id],
                'password': 'password123', 'is_active': True,
            },
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        usuario = Usuario.objects.get(email='multi@test.cl')
        self.assertEqual(usuario.ids_areas(), {self.area.id, otra.id})
        self.assertEqual({area['id'] for area in response.data['areas']}, {self.area.id, otra.id})

        response = self.client.patch(
            f'/api/configuracion/admin/usuarios/{usuario.id}/',
            {'areas_ids': [otra.id]}, format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        usuario.refresh_from_db()
        self.assertEqual(usuario.ids_areas(), {otra.id})

    def test_exige_rut_municipal_al_crear_y_editar_cuentas_antiguas(self):
        datos = {
            'nombre': 'Inspector Nuevo',
            'correo': 'sin-rut@test.cl',
            'rol': 'MUNICIPAL',
            'cargo': 'INSPECTOR',
            'area_id': self.area.id,
            'password': 'password123',
        }
        response = self.client.post(
            '/api/configuracion/admin/usuarios/', datos, format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('rut', response.data)
        self.assertFalse(Usuario.objects.filter(email='sin-rut@test.cl').exists())

        usuario = Usuario.objects.create_user(
            email='legado-sin-rut@test.cl',
            password='password123',
            nombre='Usuario legado',
            rol=RolUsuario.USUARIO_MUNICIPAL,
            area=self.area,
        )
        ruta = f'/api/configuracion/admin/usuarios/{usuario.id}/'
        response = self.client.patch(
            ruta, {'nombre': 'Usuario actualizado'}, format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('rut', response.data)

        response = self.client.patch(
            ruta, {'rut': '12.345.678-5'}, format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        usuario.refresh_from_db()
        self.assertEqual(usuario.rut, '12.345.678-5')

    def test_crea_y_actualiza_supervisor_con_empresa(self):
        response = self.client.post(
            '/api/configuracion/admin/usuarios/',
            {
                'nombre': 'Supervisor Nuevo',
                'correo': 'supervisor-nuevo@test.cl',
                'rut': '22345678-3',
                'rol': 'EMPRESA',
                'cargo': '',
                'empresa_rut': self.empresa.rut,
                'password': 'password123',
                'is_active': True,
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        usuario = Usuario.objects.get(email='supervisor-nuevo@test.cl')
        self.assertEqual(usuario.rol, RolUsuario.SUPERVISOR_EMPRESA)
        self.assertEqual(usuario.perfil_supervisor.empresa, self.empresa)
        self.assertTrue(usuario.check_password('password123'))

        response = self.client.patch(
            f'/api/configuracion/admin/usuarios/{usuario.id}/',
            {'rol': 'EMPRESA', 'empresa_rut': self.otra_empresa.rut},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        usuario.refresh_from_db()
        self.assertEqual(usuario.perfil_supervisor.empresa, self.otra_empresa)
        self.assertEqual(response.data['empresa']['rut'], self.otra_empresa.rut)

    def test_usuario_no_administrador_no_puede_administrar_usuarios(self):
        inspector = Usuario.objects.create_user(
            email='inspector@test.cl',
            password='password123',
            nombre='Inspectora',
            rol=RolUsuario.USUARIO_MUNICIPAL,
        )
        self.client.force_authenticate(user=inspector)

        response = self.client.get('/api/configuracion/admin/usuarios/')

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_exige_area_a_inspectores(self):
        response = self.client.post('/api/configuracion/admin/usuarios/', {
            'nombre': 'Municipal', 'correo': 'inspector@test.cl',
            'rol': 'MUNICIPAL', 'cargo': 'INSPECTOR', 'password': 'password123',
            'rut': '12.345.678-5',
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('area_id', response.data)
        self.assertFalse(Usuario.objects.filter(email='inspector@test.cl').exists())

    def test_director_puede_no_tener_area(self):
        response = self.client.post('/api/configuracion/admin/usuarios/', {
            'nombre': 'Directora', 'correo': 'directora@test.cl',
            'rol': 'MUNICIPAL', 'cargo': 'DIRECTOR', 'password': 'password123',
            'rut': '12.345.678-5',
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertIsNone(response.data['area'])

    def test_rechaza_area_inactiva_o_inexistente(self):
        inactiva = Area.objects.create(nombre='Unidad inactiva', activo=False)
        for area_id in (inactiva.id, inactiva.id + 1000):
            with self.subTest(area_id=area_id):
                response = self.client.post('/api/configuracion/admin/usuarios/', {
                    'nombre': 'Directora', 'correo': 'directora@test.cl',
                    'rol': 'MUNICIPAL', 'cargo': 'DIRECTOR', 'password': 'password123',
                    'rut': '12.345.678-5', 'area_id': area_id,
                }, format='json')
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn('area_id', response.data)

    def test_asigna_y_cambia_area_de_cuenta_existente(self):
        usuario = Usuario.objects.create_user(
            email='legado@test.cl', nombre='Directora existente',
            password='password123', rol=RolUsuario.DIRECTOR,
        )
        ruta = f'/api/configuracion/admin/usuarios/{usuario.id}/'
        for area in (self.area, Area.objects.create(nombre='Tránsito')):
            with self.subTest(area=area.nombre):
                response = self.client.patch(
                    ruta, {'area_id': area.id, 'rut': '12.345.678-5'}, format='json',
                )
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                usuario.refresh_from_db()
                self.assertEqual(usuario.area, area)
                self.assertEqual(response.data['area']['nombre'], area.nombre)
                self.assertTrue(usuario.check_password('password123'))

        response = self.client.patch(ruta, {'nombre': 'Nuevo nombre'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        usuario.refresh_from_db()
        self.assertEqual(usuario.area, area)

        response = self.client.patch(ruta, {'area_id': None}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        usuario.refresh_from_db()
        self.assertIsNone(usuario.area)

    def test_administrador_puede_no_tener_area(self):
        response = self.client.post('/api/configuracion/admin/usuarios/', {
            'nombre': 'Administrador', 'correo': 'otro-admin@test.cl',
            'rol': 'MUNICIPAL', 'cargo': 'ADMINISTRADOR', 'password': 'password123',
            'rut': '12.345.678-5', 'area_id': None,
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertIsNone(response.data['area'])

    def test_administra_permiso_de_contratos_solo_en_usuarios_municipales(self):
        creacion = self.client.post('/api/configuracion/admin/usuarios/', {
            'nombre': 'Inspector Contratos', 'correo': 'contratos@test.cl',
            'rut': '12345678-5', 'rol': 'MUNICIPAL', 'cargo': 'INSPECTOR',
            'area_id': self.area.id, 'password': 'password123',
            'puede_modificar_contratos': True, 'is_active': True,
        }, format='json')
        self.assertEqual(creacion.status_code, status.HTTP_201_CREATED)
        usuario = Usuario.objects.get(email='contratos@test.cl')
        self.assertTrue(usuario.puede_modificar_contratos)

        actualizacion = self.client.patch(
            f'/api/configuracion/admin/usuarios/{usuario.pk}/',
            {'puede_modificar_contratos': False}, format='json',
        )
        self.assertEqual(actualizacion.status_code, status.HTTP_200_OK)
        usuario.refresh_from_db()
        self.assertFalse(usuario.puede_modificar_contratos)

        supervisor = Usuario.objects.create_user(
            email='sup-contratos@test.cl', password='password123',
            nombre='Supervisor', rol=RolUsuario.SUPERVISOR_EMPRESA,
        )
        Supervisor.objects.create(usuario=supervisor, empresa=self.empresa)
        respuesta = self.client.patch(
            f'/api/configuracion/admin/usuarios/{supervisor.pk}/',
            {'puede_modificar_contratos': True}, format='json',
        )
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        supervisor.refresh_from_db()
        self.assertFalse(supervisor.puede_modificar_contratos)

    def test_cambiar_password_por_admin_rota_la_sesion(self):
        from uuid import uuid4
        inspector = Usuario.objects.create_user(
            email='clave@test.cl', password='password123',
            nombre='Inspector Clave', rol=RolUsuario.USUARIO_MUNICIPAL,
            area=self.area, sesion_id=uuid4(), rut='12345678-5',
        )
        sesion_anterior = inspector.sesion_id
        respuesta = self.client.patch(
            f'/api/configuracion/admin/usuarios/{inspector.pk}/',
            {'password': 'NuevaClave123!'}, format='json',
        )
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        inspector.refresh_from_db()
        self.assertNotEqual(inspector.sesion_id, sesion_anterior)
        self.assertTrue(inspector.check_password('NuevaClave123!'))

    def test_supervisor_no_puede_tener_area_municipal(self):
        response = self.client.post('/api/configuracion/admin/usuarios/', {
            'nombre': 'Supervisor', 'correo': 'supervisor-area@test.cl',
            'rol': 'EMPRESA', 'empresa_rut': self.empresa.rut,
            'password': 'password123', 'area_id': self.area.id,
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('area_id', response.data)
        self.assertFalse(Usuario.objects.filter(email='supervisor-area@test.cl').exists())

    def test_no_permite_eliminar_area_asignada(self):
        self.admin.area = self.area
        self.admin.save()
        response = self.client.delete(f'/api/configuracion/areas/{self.area.id}/')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(Area.objects.filter(pk=self.area.id).exists())

    def test_admin_no_puede_eliminarse_a_si_mismo(self):
        response = self.client.delete(f'/api/configuracion/admin/usuarios/{self.admin.id}/')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data['detail'], 'No puedes eliminar tu propia cuenta.')
        self.assertTrue(Usuario.objects.filter(pk=self.admin.id).exists())

    def test_admin_no_puede_cambiarse_el_rol_ni_desactivar_su_cuenta(self):
        ruta = f'/api/configuracion/admin/usuarios/{self.admin.id}/'
        for datos in (
            {'cargo': 'DIRECTOR', 'rut': '12345678-5'},
            {'is_active': False, 'rut': '12345678-5'},
        ):
            with self.subTest(datos=datos):
                response = self.client.patch(ruta, datos, format='json')
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn('detail', response.data)

        self.admin.refresh_from_db()
        self.assertEqual(self.admin.rol, RolUsuario.ADMINISTRADOR)
        self.assertTrue(self.admin.is_active)

        response = self.client.patch(
            ruta,
            {'nombre': 'Administradora actualizada', 'rut': '12345678-5'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.nombre, 'Administradora actualizada')


class DirectorAdministracionAPITestCase(APITestCase):
    def setUp(self):
        self.director = Usuario.objects.create_user(
            email='director@test.cl',
            password='password123',
            nombre='Directora',
            rol=RolUsuario.DIRECTOR,
        )
        self.empresa = Empresa.objects.create(
            rut='76123456-7',
            nombre='Constructora Test SpA',
        )
        self.client.force_authenticate(user=self.director)

    def test_administra_empresas(self):
        response = self.client.post(
            '/api/configuracion/admin/empresas/',
            {'rut': '77987654-3', 'nombre': 'Servicios Test Ltda.', 'activo': True},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        response = self.client.patch(
            '/api/configuracion/admin/empresas/77987654-3/',
            {'nombre': 'Servicios Nuevos Ltda.'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['nombre'], 'Servicios Nuevos Ltda.')

        response = self.client.delete('/api/configuracion/admin/empresas/77987654-3/')
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

    def test_normaliza_rut_de_empresa_al_crear(self):
        response = self.client.post(
            '/api/configuracion/admin/empresas/',
            {'rut': '11111111-1', 'nombre': 'Empresa Sin Puntos'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            Empresa.objects.get(nombre='Empresa Sin Puntos').rut, '11.111.111-1',
        )

    def test_rechaza_empresa_con_rut_duplicado_en_distinto_formato(self):
        response = self.client.post(
            '/api/configuracion/admin/empresas/',
            {'rut': '76123456-7', 'nombre': 'Constructora Duplicada'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('rut', response.data)
        self.assertEqual(Empresa.objects.filter(rut='76.123.456-7').count(), 1)

    def test_rechaza_empresa_con_rut_de_un_usuario(self):
        Usuario.objects.create_user(
            email='usuario-rut@test.cl', password='password123',
            nombre='Usuario con RUT', rut='12.345.678-5',
            rol=RolUsuario.USUARIO_MUNICIPAL,
        )
        response = self.client.post(
            '/api/configuracion/admin/empresas/',
            {'rut': '12345678-5', 'nombre': 'Empresa Duplicada'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('rut', response.data)
        self.assertFalse(Empresa.objects.filter(nombre='Empresa Duplicada').exists())

    def test_administra_areas(self):
        response = self.client.post(
            '/api/configuracion/areas/',
            {'nombre': 'Nueva área', 'activa': True},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        area_id = response.data['id']

        response = self.client.patch(
            f'/api/configuracion/areas/{area_id}/',
            {'nombre': 'Área renombrada'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['nombre'], 'Área renombrada')

        response = self.client.delete(f'/api/configuracion/areas/{area_id}/')
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

    def test_solo_administra_supervisores(self):
        inspector = Usuario.objects.create_user(
            email='inspector@test.cl',
            password='password123',
            nombre='Inspectora',
            rol=RolUsuario.USUARIO_MUNICIPAL,
        )
        supervisor = Usuario.objects.create_user(
            email='supervisor@test.cl',
            password='password123',
            nombre='Supervisor',
            rol=RolUsuario.SUPERVISOR_EMPRESA,
        )
        Supervisor.objects.create(usuario=supervisor, empresa=self.empresa)

        response = self.client.get('/api/configuracion/admin/usuarios/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            [usuario['correo'] for usuario in response.data],
            ['supervisor@test.cl'],
        )

        response = self.client.get(
            f'/api/configuracion/admin/usuarios/{inspector.id}/'
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

        response = self.client.patch(
            f'/api/configuracion/admin/usuarios/{supervisor.id}/',
            {'nombre': 'Supervisor Actualizado'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['nombre'], 'Supervisor Actualizado')

        response = self.client.post(
            '/api/configuracion/admin/usuarios/',
            {
                'nombre': 'Inspector Nuevo',
                'correo': 'nuevo@test.cl',
                'rut': '12345678-5',
                'rol': 'MUNICIPAL',
                'cargo': 'INSPECTOR',
                'area_id': Area.objects.create(nombre='Obras').id,
                'password': 'password123',
            },
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(Usuario.objects.filter(email='nuevo@test.cl').exists())

        response = self.client.post(
            '/api/configuracion/admin/usuarios/',
            {
                'nombre': 'Supervisor Nuevo',
                'correo': 'supervisor-nuevo@test.cl',
                'rol': 'EMPRESA',
                'empresa_rut': self.empresa.rut,
                'password': 'password123',
            },
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        usuario = Usuario.objects.get(email='supervisor-nuevo@test.cl')
        self.assertEqual(usuario.rol, RolUsuario.SUPERVISOR_EMPRESA)

    def test_no_accede_a_configuracion_exclusiva(self):
        for ruta in (
            '/api/configuracion/prioridades/',
            '/api/configuracion/destinatarios/',
        ):
            with self.subTest(ruta=ruta):
                response = self.client.post(ruta, {}, format='json')
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_no_puede_modificar_su_propia_cuenta_ni_hacerse_admin(self):
        ruta = f'/api/configuracion/admin/usuarios/{self.director.id}/'
        response = self.client.patch(
            ruta, {'cargo': 'ADMINISTRADOR'}, format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.director.refresh_from_db()
        self.assertEqual(self.director.rol, RolUsuario.DIRECTOR)

    def test_no_puede_modificar_administradores(self):
        admin = Usuario.objects.create_user(
            email='admin-ajeno@test.cl',
            password='password123',
            nombre='Administrador ajeno',
            rol=RolUsuario.ADMINISTRADOR,
        )
        response = self.client.patch(
            f'/api/configuracion/admin/usuarios/{admin.id}/',
            {'nombre': 'Modificado'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        admin.refresh_from_db()
        self.assertEqual(admin.nombre, 'Administrador ajeno')

    def test_no_puede_crear_administradores(self):
        response = self.client.post(
            '/api/configuracion/admin/usuarios/',
            {
                'nombre': 'Admin Nuevo',
                'correo': 'admin-nuevo@test.cl',
                'rut': '12345678-5',
                'rol': 'MUNICIPAL',
                'cargo': 'ADMINISTRADOR',
                'password': 'password123',
            },
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(
            Usuario.objects.filter(email='admin-nuevo@test.cl').exists()
        )

    def test_no_puede_convertir_supervisor_en_administrador(self):
        supervisor = Usuario.objects.create_user(
            email='supervisor-rol@test.cl',
            password='password123',
            nombre='Supervisor',
            rol=RolUsuario.SUPERVISOR_EMPRESA,
        )
        Supervisor.objects.create(usuario=supervisor, empresa=self.empresa)
        response = self.client.patch(
            f'/api/configuracion/admin/usuarios/{supervisor.id}/',
            {'rol': 'MUNICIPAL', 'cargo': 'ADMINISTRADOR'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        supervisor.refresh_from_db()
        self.assertEqual(supervisor.rol, RolUsuario.SUPERVISOR_EMPRESA)


class DestinatariosAPITestCase(APITestCase):
    def setUp(self):
        self.admin = Usuario.objects.create_user(
            email='admin-dest@test.cl',
            password='password123',
            nombre='Administradora',
            rol=RolUsuario.ADMINISTRADOR,
        )
        self.area = Area.objects.create(nombre='Obras Destinatarios')
        self.empresa = Empresa.objects.create(
            rut='77123456-8',
            nombre='Empresa Destinatarios',
        )
        self.client.force_authenticate(self.admin)

    def test_alcance_exige_area_o_empresa(self):
        respuesta = self.client.post(
            '/api/configuracion/destinatarios/',
            {'nombre': 'Obras', 'correo': 'obras@test.cl', 'area_id': self.area.id, 'empresa_rut': None},
            format='json',
        )
        self.assertEqual(respuesta.status_code, status.HTTP_201_CREATED)
        self.assertEqual(respuesta.data['area']['id'], self.area.id)
        self.assertIsNone(respuesta.data['empresa'])

        respuesta = self.client.post(
            '/api/configuracion/destinatarios/',
            {'nombre': 'Empresa', 'correo': 'empresa@test.cl', 'area_id': None, 'empresa_rut': self.empresa.rut},
            format='json',
        )
        self.assertEqual(respuesta.status_code, status.HTTP_201_CREATED)
        self.assertIsNone(respuesta.data['area'])
        self.assertEqual(respuesta.data['empresa']['rut'], self.empresa.rut)

        invalidos = (
            {'nombre': 'Ambos', 'correo': 'ambos@test.cl', 'area_id': self.area.id, 'empresa_rut': self.empresa.rut},
            {'nombre': 'Ninguno', 'correo': 'ninguno@test.cl'},
            {'nombre': 'Inexistente', 'correo': 'inexistente@test.cl', 'empresa_rut': '99999999-9'},
        )
        for datos in invalidos:
            with self.subTest(nombre=datos['nombre']):
                respuesta = self.client.post(
                    '/api/configuracion/destinatarios/', datos, format='json',
                )
                self.assertEqual(respuesta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(DestinatarioNotificacion.objects.count(), 2)


class PrioridadesAPITestCase(APITestCase):
    def setUp(self):
        self.admin = Usuario.objects.create_user(
            email='admin-prioridades@test.cl',
            password='password123',
            nombre='Administradora',
            rol=RolUsuario.ADMINISTRADOR,
        )
        self.client.force_authenticate(user=self.admin)

    def test_rechaza_prioridad_sin_dias_habiles(self):
        response = self.client.post(
            '/api/configuracion/prioridades/',
            {'nombre': 'Sin plazo', 'dias_habiles': 0},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            response.data['dias_habiles'],
            ['El plazo debe ser de al menos 1 día hábil.'],
        )
        self.assertFalse(Prioridad.objects.filter(nombre='Sin plazo').exists())


class ConfiguracionAvisosTicketAPITestCase(APITestCase):
    def setUp(self):
        self.admin = Usuario.objects.create_user(
            email='admin-avisos@test.cl',
            password='password123',
            nombre='Administradora',
            rol=RolUsuario.ADMINISTRADOR,
        )
        self.client.force_authenticate(user=self.admin)

    def test_guarda_y_expone_configuracion_de_tickets(self):
        respuesta = self.client.patch(
            '/api/configuracion/',
            {
                'dias_anticipacion_ticket': 4,
                'repetir_avisos_ticket': False,
                'frecuencia_avisos_ticket_dias': 3,
            },
            format='json',
        )

        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        self.assertEqual(respuesta.data['dias_anticipacion_ticket'], 4)
        self.assertFalse(respuesta.data['repetir_avisos_ticket'])
        self.assertEqual(respuesta.data['frecuencia_avisos_ticket_dias'], 3)
        self.assertEqual(
            ParametroSistema.objects.get(clave='FRECUENCIA_RECORDATORIO_DIAS').valor,
            '3',
        )

        invalida = self.client.patch(
            '/api/configuracion/',
            {'dias_anticipacion_ticket': 0},
            format='json',
        )
        self.assertEqual(invalida.status_code, status.HTTP_400_BAD_REQUEST)

    def test_dias_maximos_postergacion_no_supera_el_plazo_mayor(self):
        Prioridad.objects.create(nombre='Urgente', dias_habiles=1, orden=1)
        Prioridad.objects.create(nombre='Normal', dias_habiles=10, orden=4)

        inicial = self.client.get('/api/configuracion/')
        self.assertEqual(inicial.data['dias_maximos_postergacion'], 10)

        guardada = self.client.patch(
            '/api/configuracion/',
            {'dias_maximos_postergacion': 7},
            format='json',
        )
        self.assertEqual(guardada.status_code, status.HTTP_200_OK)
        self.assertEqual(guardada.data['dias_maximos_postergacion'], 7)

        invalida = self.client.patch(
            '/api/configuracion/',
            {'dias_maximos_postergacion': 11},
            format='json',
        )
        self.assertEqual(invalida.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('dias_maximos_postergacion', invalida.data)


class DatosInicialesAreasTestCase(TestCase):
    def test_datos_iniciales_conservan_usuarios_sin_sobrescribir_asignaciones(self):
        transito = Area.objects.create(nombre='Tránsito')
        carolina = Usuario.objects.create_user(
            email='carolina.vega@nacimiento.cl', nombre='Carolina Vega',
            password='clave-personal', rol=RolUsuario.USUARIO_MUNICIPAL, area=transito,
        )

        call_command('poblar_datos_iniciales', '--noinput', stdout=StringIO())

        carolina.refresh_from_db()
        self.assertEqual(carolina.area, transito)
        self.assertTrue(carolina.check_password('clave-personal'))
        for correo in ('director.obras@nacimiento.cl', 'jorge.paredes@nacimiento.cl'):
            self.assertEqual(Usuario.objects.get(email=correo).area.nombre, 'Obras Municipales')
        self.assertIsNone(Usuario.objects.get(email='admin@nacimiento.cl').area_id)
        self.assertFalse(Usuario.objects.filter(
            rol=RolUsuario.SUPERVISOR_EMPRESA, area__isnull=False,
        ).exists())
        creados = {
            'losandes@nacimiento.cl': '76.123.456-7',
            'pavimentos@nacimiento.cl': '78.456.789-0',
            'verdesur@nacimiento.cl': '77.890.123-4',
            'mvcentro@nacimiento.cl': '79.567.890-1',
        }
        for correo, rut in creados.items():
            supervisor = Supervisor.objects.get(usuario__email=correo)
            self.assertEqual(supervisor.empresa.rut, rut)
            self.assertTrue(supervisor.usuario.check_password('demo1234'))


class PoblarDatosInicialesTestCase(TestCase):
    def test_reemplaza_datos_y_deja_diez_tickets_con_estados_variados(self):
        temp_media = tempfile.mkdtemp()
        with override_settings(MEDIA_ROOT=temp_media):
            os.makedirs(os.path.join(temp_media, 'adjuntos_tickets'), exist_ok=True)
            os.makedirs(os.path.join(temp_media, 'borradores'), exist_ok=True)

            area = Area.objects.create(nombre='Obras Municipales')
            prioridad = Prioridad.objects.create(nombre='Normal', dias_habiles=5)
            operador = Usuario.objects.create_user(
                email='operador@test.cl', password='clave-personal',
                nombre='Operador Existente', rol=RolUsuario.USUARIO_MUNICIPAL, area=area,
            )
            empresa = Empresa.objects.create(rut='11111111-1', nombre='Empresa Antigua')
            contrato = Contrato.objects.create(
                codigo='CT-ANTIGUO', nombre='Contrato Antiguo', empresa=empresa,
                fecha_inicio='2026-01-01', fecha_termino='2026-12-31',
            )
            ticket = Ticket.objects.create(
                codigo='FIS-ANTIGUO', numero=999, anio=2026, empresa=empresa, area=area,
                contrato=contrato, prioridad=prioridad, creado_por=operador,
                estado='ABIERTO', descripcion='Ticket que debe desaparecer',
                plazo_dias_habiles=5, fecha_vencimiento='2026-12-31',
            )
            TicketActuacion.objects.create(ticket=ticket, usuario=operador, tipo='creacion')
            BorradorTicket.objects.create(usuario=operador, datos={'descripcion': 'Borrador antiguo'})

            call_command('poblar_datos_iniciales', '--noinput', stdout=StringIO())

            self.assertFalse(Ticket.objects.filter(codigo='FIS-ANTIGUO').exists())
            self.assertEqual(Ticket.objects.count(), 10)
            self.assertFalse(Ticket.objects.filter(latitud__isnull=True).exists())
            self.assertFalse(Ticket.objects.filter(longitud__isnull=True).exists())
            self.assertEqual(
                set(Ticket.objects.values_list('direccion', flat=True)),
                {
                    'Calle Los Copihues s/n',
                    'Plaza Leighton, Nacimiento',
                    'Avenida Estación 484',
                    'Calle San Martín 480',
                    'Sendero Parque Río Vergara',
                    'Avenida General Prieto 880',
                    'Calle Los Notros s/n',
                    'Plaza Los Castaños',
                    'Avenida Julio Hemmelmann 1115',
                    'Pablo Neruda 1281',
                },
            )
            self.assertEqual(
                set(Empresa.objects.values_list('direccion_comercial', 'direccion_base')),
                {
                    (
                        'San Martín 493, Nacimiento',
                        'Oficina de obra, Avenida Julio Hemmelmann 816, Nacimiento',
                    ),
                    (
                        'Santiago Romero 1058, Nacimiento',
                        'Base de operaciones, Camino La Suerte 500, Nacimiento',
                    ),
                    (
                        'Avenida Julio Hemmelmann 870, Nacimiento',
                        'Planta de áridos, Ruta 156, Nacimiento',
                    ),
                    (
                        'San Martín 477, Nacimiento',
                        'Base de mantención, Pasaje Estación 46, Nacimiento',
                    ),
                },
            )
            self.assertEqual(BorradorTicket.objects.count(), 0)
            self.assertFalse(Empresa.objects.filter(rut='11111111-1').exists())

            empresa_demo = Empresa.objects.get(rut='76.123.456-7')
            self.assertEqual(
                empresa_demo.contacto_administrador_correo,
                'rodrigo.salazar@losandes.cl',
            )
            contrato_demo = Contrato.objects.get(codigo='CT-2024-018')
            self.assertEqual(contrato_demo.id_licitacion, '1050-12-LR24')
            self.assertEqual(str(contrato_demo.monto_actual), '45800000.00')
            self.assertEqual(contrato_demo.historial_montos.count(), 1)
            self.assertEqual(
                contrato_demo.historial_montos.get().motivo,
                'Reajuste IPC 2026',
            )

            estados = {estado: Ticket.objects.filter(estado=estado).count() for estado in EstadoTicket.values}
            self.assertEqual(estados[EstadoTicket.ABIERTO], 2)
            self.assertEqual(estados[EstadoTicket.RESPONDIDO], 2)
            self.assertEqual(estados[EstadoTicket.REQUIERE_NUEVA_SUBSANACION], 2)
            self.assertEqual(estados[EstadoTicket.VENCIDO], 1)
            self.assertEqual(estados[EstadoTicket.SUBSANADO_CONFORME], 1)
            self.assertEqual(estados[EstadoTicket.CERRADO], 2)

            for demo in Ticket.objects.all():
                self.assertTrue(
                    demo.actuaciones.filter(tipo=TipoActuacion.CREACION).exists(),
                    demo.codigo,
                )
                estado = ""
                for actuacion in demo.actuaciones.order_by('created_at', 'pk'):
                    if actuacion.estado_anterior:
                        self.assertEqual(actuacion.estado_anterior, estado, demo.codigo)
                    if actuacion.estado_nuevo:
                        estado = actuacion.estado_nuevo
                self.assertEqual(estado, demo.estado, demo.codigo)
            for cerrado in Ticket.objects.filter(estado=EstadoTicket.CERRADO):
                self.assertIsNotNone(cerrado.fecha_cierre)
                self.assertIsNotNone(cerrado.cerrado_por_id)
            for conforme in Ticket.objects.filter(estado=EstadoTicket.SUBSANADO_CONFORME):
                self.assertIsNotNone(conforme.fecha_subsanado)
                self.assertIsNotNone(conforme.subsanado_por_id)

            operador.refresh_from_db()
            self.assertTrue(operador.check_password('clave-personal'))
            self.assertEqual(operador.rol, RolUsuario.USUARIO_MUNICIPAL)
            self.assertEqual(operador.area, area)

            call_command('poblar_datos_iniciales', '--noinput', stdout=StringIO())
            self.assertEqual(Ticket.objects.count(), 10)
            self.assertFalse(os.path.exists(os.path.join(temp_media, 'adjuntos_tickets')))
            self.assertFalse(os.path.exists(os.path.join(temp_media, 'borradores')))


class BorrarDatosCommandTestCase(TestCase):
    def test_borra_datos_y_deja_catalogos_mas_admin(self):
        temp_media = tempfile.mkdtemp()
        with override_settings(MEDIA_ROOT=temp_media):
            os.makedirs(os.path.join(temp_media, "adjuntos_tickets"), exist_ok=True)
            os.makedirs(os.path.join(temp_media, "borradores"), exist_ok=True)

            area = Area.objects.create(nombre="Obras Municipales")
            prioridad = Prioridad.objects.create(nombre="Alta", dias_habiles=3, orden=1)
            DestinatarioNotificacion.objects.create(
                nombre="Externo", correo="externo@test.cl", area=area,
            )

            Usuario.objects.create_user(
                email="otro@test.cl",
                password="pass1234",
                nombre="Otro Usuario",
                rol=RolUsuario.USUARIO_MUNICIPAL,
                area=area,
            )

            empresa = Empresa.objects.create(rut="11111111-1", nombre="Empresa Test")
            contrato = Contrato.objects.create(
                codigo="CT-2026-001",
                nombre="Contrato Test",
                empresa=empresa,
                fecha_inicio="2026-01-01",
                fecha_termino="2026-12-31",
            )

            ticket = Ticket.objects.create(
                codigo="FIS-2026-0001",
                numero=1,
                empresa=empresa,
                area=area,
                contrato=contrato,
                prioridad=prioridad,
                creado_por=Usuario.objects.get(email="otro@test.cl"),
                estado="ABIERTO",
                descripcion="Ticket de prueba",
                plazo_dias_habiles=3,
                fecha_vencimiento="2026-12-31",
            )
            TicketActuacion.objects.create(
                ticket=ticket, tipo="creacion", usuario=Usuario.objects.get(email="otro@test.cl")
            )

            call_command("borrar_datos", "--noinput", stdout=StringIO())

            self.assertEqual(Ticket.objects.count(), 0)
            self.assertEqual(TicketActuacion.objects.count(), 0)
            self.assertEqual(Empresa.objects.count(), 0)
            self.assertEqual(Contrato.objects.count(), 0)
            self.assertEqual(DestinatarioNotificacion.objects.count(), 0)

            self.assertEqual(Usuario.objects.count(), 1)
            admin = Usuario.objects.get()
            self.assertEqual(admin.email, "admin@nacimiento.cl")
            self.assertTrue(admin.check_password("admin1234"))
            self.assertEqual(admin.rol, RolUsuario.ADMINISTRADOR)

            self.assertEqual(Area.objects.count(), 1)
            self.assertEqual(Prioridad.objects.count(), 1)

            self.assertFalse(os.path.exists(os.path.join(temp_media, "adjuntos_tickets")))
            self.assertFalse(os.path.exists(os.path.join(temp_media, "borradores")))


class BasicCommandTestCase(TestCase):
    def test_crea_admin_areas_y_prioridades_y_se_puede_repetir(self):
        call_command("basic", stdout=StringIO())
        call_command("basic", stdout=StringIO())

        admin = Usuario.objects.get(email="admin@nacimiento.cl")
        self.assertTrue(admin.is_superuser)
        self.assertTrue(admin.check_password("admin1234"))
        self.assertEqual(Area.objects.count(), 6)
        self.assertEqual(Prioridad.objects.count(), 5)
