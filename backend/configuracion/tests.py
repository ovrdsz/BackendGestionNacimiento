from rest_framework import status
from rest_framework.test import APITestCase

from contratos.models import Empresa, Supervisor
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
        self.client.force_authenticate(user=self.admin)

    def test_listado_usa_roles_y_empresa_del_frontend(self):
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
        usuarios = {usuario['correo']: usuario for usuario in response.data}
        self.assertEqual(usuarios['inspector@test.cl']['rol'], 'MUNICIPAL')
        self.assertEqual(usuarios['inspector@test.cl']['cargo'], 'INSPECTOR')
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
                'password': 'password123',
                'is_active': True,
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        usuario = Usuario.objects.get(email='nuevo@test.cl')
        self.assertEqual(usuario.rol, RolUsuario.USUARIO_MUNICIPAL)
        self.assertTrue(usuario.check_password('password123'))
        self.assertEqual(response.data['rol'], 'MUNICIPAL')
        self.assertEqual(response.data['cargo'], 'INSPECTOR')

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
