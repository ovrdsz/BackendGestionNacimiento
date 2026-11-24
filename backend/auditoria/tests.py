from datetime import date
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from rest_framework import status
from rest_framework.test import APIClient

from configuracion.models import Area, Prioridad
from contratos.models import Contrato, Empresa, Supervisor
from tickets.models import Ticket
from tickets.servicios import crear_ticket_servicio, generar_enlace_consulta_servicio
from usuarios.models import RolUsuario, Usuario
from .middleware import clasificar_evento
from .models import AccionAuditoria, RegistroAuditoria
from .servicios import registrar_actividad


class ClasificacionEventosTests(SimpleTestCase):
    def test_lectura_del_detalle_no_se_audita(self):
        self.assertIsNone(clasificar_evento('GET', '/api/tickets/FIS-2026-0001/', 200))
        self.assertIsNone(clasificar_evento('POST', '/api/tickets/FIS-2026-0001/visto/', 204))

    def test_acciones_del_ticket(self):
        self.assertEqual(
            clasificar_evento('POST', '/api/tickets/FIS-2026-0001/actuaciones/', 201),
            (AccionAuditoria.REGISTRAR_ACTUACION, 'Ticket', 'FIS-2026-0001'),
        )
        self.assertEqual(
            clasificar_evento('PATCH', '/api/tickets/FIS-2026-0001/', 200),
            (AccionAuditoria.MODIFICAR_TICKET, 'Ticket', 'FIS-2026-0001'),
        )
        self.assertEqual(
            clasificar_evento('POST', '/api/tickets/FIS-2026-0001/cerrar/', 200),
            (AccionAuditoria.CERRAR_TICKET, 'Ticket', 'FIS-2026-0001'),
        )

    def test_crud_administrativo(self):
        self.assertEqual(
            clasificar_evento('PATCH', '/api/configuracion/admin/usuarios/5/', 200),
            (AccionAuditoria.MODIFICAR, 'Usuario', '5'),
        )
        self.assertEqual(
            clasificar_evento('DELETE', '/api/v1/configuracion/admin/empresas/76123456-7/', 204),
            (AccionAuditoria.ELIMINAR, 'Empresa', '76123456-7'),
        )

    def test_panel_tecnico_de_django(self):
        self.assertEqual(
            clasificar_evento('POST', '/admin/tickets/ticket/5/delete/', 302),
            (AccionAuditoria.ELIMINAR, 'Administración Django', ''),
        )
        self.assertIsNone(clasificar_evento('POST', '/admin/login/', 302))

    def test_ignora_fallos_y_autoguardado(self):
        self.assertIsNone(clasificar_evento('PATCH', '/api/tickets/FIS-2026-0001/', 400))
        self.assertIsNone(clasificar_evento('PATCH', '/api/borradores/uuid/', 200))
        self.assertIsNone(clasificar_evento('POST', '/api/auth/refresh/', 200))
        self.assertIsNone(clasificar_evento('GET', '/api/tickets/', 200))


class AuditoriaApiTests(TestCase):
    def setUp(self):
        self.area = Area.objects.create(nombre='Obras Municipales')
        self.prioridad = Prioridad.objects.create(nombre='Normal', dias_habiles=5, orden=4)
        self.admin = Usuario.objects.create_user(
            email='admin@test.cl',
            password='pass',
            nombre='Admin Test',
            rut='11111111-1',
            rol=RolUsuario.ADMINISTRADOR,
        )
        self.inspector = Usuario.objects.create_user(
            email='inspector@test.cl',
            password='pass',
            nombre='Inspector Test',
            rut='22222222-2',
            rol=RolUsuario.USUARIO_MUNICIPAL,
            area=self.area,
        )
        self.empresa = Empresa.objects.create(
            rut='76123456-7',
            nombre='Constructora Test SpA',
        )
        Contrato.objects.create(
            codigo='CT-2026-001',
            nombre='Contrato de prueba',
            empresa=self.empresa,
            fecha_inicio=date(2025, 1, 1),
            fecha_termino=date(2030, 12, 31),
        )
        self.usuario_supervisor = Usuario.objects.create_user(
            email='supervisor@test.cl',
            password='pass',
            nombre='Supervisor Test',
            rut='33333333-3',
            rol=RolUsuario.SUPERVISOR_EMPRESA,
        )
        self.supervisor = Supervisor.objects.create(
            usuario=self.usuario_supervisor,
            empresa=self.empresa,
            area=self.area,
        )
        self.ticket = crear_ticket_servicio(
            creador=self.inspector,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad,
            descripcion='Falta señalética de seguridad.',
            fecha_observacion=date(2026, 10, 5),
        )
        self.client = APIClient()

    def test_admin_lista_el_registro(self):
        registrar_actividad(
            self.admin,
            AccionAuditoria.VER_TICKET,
            entidad='Ticket',
            entidad_id=self.ticket.codigo,
        )
        self.client.force_authenticate(self.admin)
        respuesta = self.client.get('/api/auditoria/')

        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        self.assertEqual(respuesta.data['count'], 1)
        self.assertEqual(respuesta.data['results'][0]['accion'], AccionAuditoria.VER_TICKET)
        self.assertEqual(respuesta.data['results'][0]['usuario_nombre'], 'Admin Test')

    def test_no_admin_no_accede(self):
        self.client.force_authenticate(self.inspector)
        self.assertEqual(self.client.get('/api/auditoria/').status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(
            self.client.get('/api/auditoria/exportar/').status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_exporta_csv_y_registra_la_exportacion(self):
        registrar_actividad(
            self.admin,
            AccionAuditoria.VER_TICKET,
            entidad='Ticket',
            entidad_id=self.ticket.codigo,
        )
        self.client.force_authenticate(self.admin)
        respuesta = self.client.get('/api/auditoria/exportar/')

        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        self.assertTrue(respuesta['Content-Type'].startswith('text/csv'))
        contenido = respuesta.content.decode('utf-8-sig')
        self.assertIn('Abrió un ticket', contenido)
        self.assertIn(self.ticket.codigo, contenido)
        self.assertTrue(
            RegistroAuditoria.objects.filter(accion=AccionAuditoria.EXPORTAR).exists()
        )

    def test_filtra_por_accion(self):
        registrar_actividad(self.admin, AccionAuditoria.INICIO_SESION)
        registrar_actividad(self.admin, AccionAuditoria.ELIMINAR, entidad='Usuario', entidad_id='9')
        self.client.force_authenticate(self.admin)
        respuesta = self.client.get('/api/auditoria/', {'accion': AccionAuditoria.ELIMINAR})

        self.assertEqual(respuesta.data['count'], 1)
        self.assertEqual(respuesta.data['results'][0]['entidad_id'], '9')

    def test_consulta_publica_registra_sin_guardar_el_token(self):
        enlace = generar_enlace_consulta_servicio(self.ticket, self.admin)
        self.client.force_authenticate(None)
        respuesta = self.client.get(f'/api/consulta/{enlace.token}/')

        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        registro = RegistroAuditoria.objects.get(accion=AccionAuditoria.VER_TICKET_PUBLICO)
        self.assertEqual(registro.entidad_id, self.ticket.codigo)
        self.assertNotIn(enlace.token, registro.ruta)

    def test_exportacion_neutraliza_formulas_de_hoja(self):
        Usuario.objects.create_user(
            email='formula@test.cl',
            password='pass',
            nombre='=SUM(1,1)',
            rut='44444444-4',
            rol=RolUsuario.USUARIO_MUNICIPAL,
        )
        registrar_actividad(
            Usuario.objects.get(email='formula@test.cl'),
            AccionAuditoria.INICIO_SESION,
        )
        self.client.force_authenticate(self.admin)
        respuesta = self.client.get('/api/auditoria/exportar/')

        self.assertIn("'=SUM(1,1)", respuesta.content.decode('utf-8-sig'))

    def test_lectura_del_detalle_no_genera_eventos(self):
        self.client.force_login(self.admin)
        respuesta = self.client.get(f'/api/tickets/{self.ticket.codigo}/')

        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        self.assertFalse(RegistroAuditoria.objects.exists())

    def test_apertura_explicita_se_registra_una_sola_vez(self):
        self.client.force_authenticate(self.admin)

        for _ in range(2):
            respuesta = self.client.post(f'/api/tickets/{self.ticket.codigo}/visto/')
            self.assertEqual(respuesta.status_code, status.HTTP_204_NO_CONTENT)

        registros = RegistroAuditoria.objects.filter(
            accion=AccionAuditoria.VER_TICKET,
            entidad_id=self.ticket.codigo,
            usuario=self.admin,
        )
        self.assertEqual(registros.count(), 1)
        self.assertEqual(registros.get().metodo, 'POST')

    def test_middleware_ignora_lecturas_fallidas(self):
        self.client.force_login(self.admin)
        respuesta = self.client.get('/api/tickets/FIS-2026-9999/')

        self.assertEqual(respuesta.status_code, status.HTTP_404_NOT_FOUND)
        self.assertFalse(RegistroAuditoria.objects.exists())

    def test_creacion_de_ticket_guarda_el_codigo(self):
        self.client.force_authenticate(self.inspector)
        respuesta = self.client.post(
            '/api/tickets/',
            {
                'empresa_rut': self.empresa.rut,
                'area': self.area.nombre,
                'prioridad': self.prioridad.nombre,
                'fecha_observacion': '2026-10-05',
                'descripcion': 'Nueva observación detectada.',
                'direccion': 'Calle Principal 100',
            },
            format='json',
        )

        self.assertEqual(respuesta.status_code, status.HTTP_201_CREATED, respuesta.data)
        codigo = respuesta.data['codigo']
        self.assertTrue(
            RegistroAuditoria.objects.filter(
                accion=AccionAuditoria.CREAR_TICKET,
                entidad_id=codigo,
                usuario=self.inspector,
            ).exists()
        )


class BorrarAuditoriaCommandTests(TestCase):
    def test_borra_todos_los_registros_con_noinput(self):
        RegistroAuditoria.objects.create(accion=AccionAuditoria.INICIO_SESION)
        salida = StringIO()

        call_command('borrar_auditoria', '--noinput', stdout=salida)

        self.assertFalse(RegistroAuditoria.objects.exists())
        self.assertIn('1', salida.getvalue())

    @patch('builtins.input', return_value='n')
    def test_cancelar_conserva_los_registros(self, _input):
        RegistroAuditoria.objects.create(accion=AccionAuditoria.INICIO_SESION)

        call_command('borrar_auditoria', stdout=StringIO())

        self.assertTrue(RegistroAuditoria.objects.exists())
