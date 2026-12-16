from datetime import date, timedelta

from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from configuracion.models import Area, ParametroSistema
from usuarios.models import RolUsuario, Usuario

from .models import Contrato, Empresa, Supervisor


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class ContratoAPITestCase(APITestCase):
    def test_impide_carga_anticipada_aunque_se_envie_inactivo(self):
        hoy = timezone.localdate()
        Contrato.objects.create(
            codigo='CT-ACTUAL', nombre='Actual', empresa=self.empresa,
            fecha_inicio=hoy, fecha_termino=hoy + timedelta(days=20),
        )
        for activo in (True, False):
            respuesta = self.client.post('/api/contratos/', {
                'codigo': 'CT-FUTURO', 'nombre': 'Futuro', 'empresa_rut': self.empresa.rut,
                'fecha_inicio': (hoy + timedelta(days=21)).isoformat(),
                'fecha_termino': (hoy + timedelta(days=60)).isoformat(), 'activo': activo,
            }, format='json')
            self.assertEqual(respuesta.status_code, 400)
            self.assertIn('empresa', respuesta.data)

    def test_prorroga_no_acorta_ni_solapa_y_conserva_datos(self):
        hoy = timezone.localdate()
        anterior = Contrato.objects.create(
            codigo='CT-ANTERIOR', nombre='Anterior', empresa=self.empresa,
            fecha_inicio=hoy - timedelta(days=30), fecha_termino=hoy - timedelta(days=1),
        )
        actual = Contrato.objects.create(
            codigo='CT-ACTUAL', nombre='Actual', empresa=self.empresa,
            fecha_inicio=hoy, fecha_termino=hoy + timedelta(days=20),
        )
        respuesta = self.client.patch(f'/api/contratos/{anterior.codigo}/', {
            'fecha_termino': hoy.isoformat(),
        }, format='json')
        self.assertEqual(respuesta.status_code, 400)
        ruta = f'/api/contratos/{actual.codigo}/'
        for datos in ({'fecha_termino': (hoy + timedelta(days=10)).isoformat()}, {'nombre': 'Cambiado'}, {'activo': False}):
            self.assertEqual(self.client.patch(ruta, datos, format='json').status_code, 400)
        self.assertEqual(self.client.patch(ruta, {
            'fecha_termino': (hoy + timedelta(days=40)).isoformat(),
        }, format='json').status_code, 200)
        actual.refresh_from_db()
        self.assertEqual(actual.fecha_termino, hoy + timedelta(days=40))
        self.assertEqual(actual.dias_respuesta_ticket, 5)
        self.assertEqual(actual.nombre, 'Actual')

    def test_actualiza_licitacion_y_monto_con_historial(self):
        hoy = timezone.localdate()
        contrato = Contrato.objects.create(
            codigo='CT-MONTO', nombre='Monto', empresa=self.empresa,
            fecha_inicio=hoy, fecha_termino=hoy + timedelta(days=20),
        )
        ruta = f'/api/contratos/{contrato.codigo}/'

        sin_motivo = self.client.patch(
            ruta, {'monto_actual': '1000000'}, format='json',
        )
        self.assertEqual(sin_motivo.status_code, 400)
        self.assertIn('motivo_monto', sin_motivo.data)

        primera = self.client.patch(ruta, {
            'id_licitacion': 'LIC-2026-001',
            'monto_actual': '1000000',
            'motivo_monto': 'Reajuste IPC',
        }, format='json')
        self.assertEqual(primera.status_code, 200, primera.data)
        contrato.refresh_from_db()
        self.assertEqual(contrato.id_licitacion, 'LIC-2026-001')
        self.assertEqual(str(contrato.monto_actual), '1000000.00')
        historial = contrato.historial_montos.get()
        self.assertIsNone(historial.monto_anterior)
        self.assertEqual(str(historial.monto_nuevo), '1000000.00')
        self.assertEqual(historial.motivo, 'Reajuste IPC')
        self.assertEqual(historial.usuario, self.usuario)

        segunda = self.client.patch(ruta, {
            'monto_actual': '1200000',
            'motivo_monto': 'Modificación de contrato',
        }, format='json')
        self.assertEqual(segunda.status_code, 200)
        contrato.refresh_from_db()
        self.assertEqual(contrato.historial_montos.count(), 2)
        ultimo = contrato.historial_montos.first()
        self.assertEqual(str(ultimo.monto_anterior), '1000000.00')
        self.assertEqual(str(ultimo.monto_nuevo), '1200000.00')

        listado = self.client.get('/api/contratos/').data
        self.assertEqual(listado[0]['id_licitacion'], 'LIC-2026-001')
        self.assertEqual(str(listado[0]['monto_actual']), '1200000.00')

    def test_empresa_acepta_correo_de_contacto_igual_al_de_un_supervisor(self):
        Usuario.objects.create_user(
            email='jefe@empresa.cl', password='pass', nombre='Jefe zonal',
            rut='22.222.222-2', rol=RolUsuario.SUPERVISOR_EMPRESA,
        )
        respuesta = self.client.patch(
            f'/api/configuracion/admin/empresas/{self.empresa.rut}/',
            {
                'direccion_comercial': 'Av. Comercial 123',
                'direccion_base': 'Base Nacimiento, Camino 45',
                'contacto_administrador_nombre': 'Jefe zonal',
                'contacto_administrador_correo': 'jefe@empresa.cl',
                'contacto_administrador_telefono': '+56911112222',
                'contacto_supervisor_nombre': 'Jefe zonal',
                'contacto_supervisor_correo': 'jefe@empresa.cl',
                'contacto_supervisor_telefono': '+56911112222',
            },
            format='json',
        )
        self.assertEqual(respuesta.status_code, 200)
        self.empresa.refresh_from_db()
        self.assertEqual(self.empresa.direccion_comercial, 'Av. Comercial 123')
        self.assertEqual(self.empresa.contacto_administrador_correo, 'jefe@empresa.cl')
        self.assertEqual(self.empresa.contacto_supervisor_correo, 'jefe@empresa.cl')

    def setUp(self):
        self.usuario = Usuario.objects.create_user(
            email="admin@test.cl",
            password="pass",
            nombre="Admin",
            rut="11.111.111-1",
            rol=RolUsuario.ADMINISTRADOR,
        )
        self.empresa = Empresa.objects.create(
            rut="76.123.456-7",
            nombre="Constructora Los Andes SpA",
        )
        self.client.force_authenticate(user=self.usuario)

    def test_listado_usa_campos_planos_de_empresa(self):
        Contrato.objects.create(
            codigo="CT-2026-001",
            nombre="Mantención de vías",
            empresa=self.empresa,
            fecha_inicio=date(2026, 1, 1),
            fecha_termino=date(2026, 12, 31),
            dias_respuesta_ticket=5,
        )

        response = self.client.get("/api/contratos/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        contrato = response.data[0]
        self.assertEqual(contrato["empresa_rut"], self.empresa.rut)
        self.assertEqual(contrato["empresa_nombre"], self.empresa.nombre)
        self.assertEqual(contrato["dias_respuesta_ticket"], 5)

    def test_vigencia_considera_fechas_y_estado_activo(self):
        hoy = timezone.localdate()
        casos = [
            ("CT-VIGENTE", hoy - timedelta(days=1), hoy + timedelta(days=1), True, True),
            ("CT-INICIA-HOY", hoy, hoy + timedelta(days=1), True, True),
            ("CT-TERMINA-HOY", hoy - timedelta(days=1), hoy, True, True),
            ("CT-FUTURO", hoy + timedelta(days=1), hoy + timedelta(days=30), True, False),
            ("CT-VENCIDO", hoy - timedelta(days=30), hoy - timedelta(days=1), True, False),
            ("CT-INACTIVO", hoy - timedelta(days=1), hoy + timedelta(days=1), False, False),
        ]
        for codigo, inicio, termino, activo, _ in casos:
            Contrato.objects.create(
                codigo=codigo,
                nombre=codigo,
                empresa=self.empresa,
                fecha_inicio=inicio,
                fecha_termino=termino,
                dias_respuesta_ticket=5,
                activo=activo,
            )

        response = self.client.get("/api/contratos/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        vigencia = {contrato["codigo"]: contrato["vigente"] for contrato in response.data}
        self.assertEqual(
            vigencia,
            {codigo: esperado for codigo, _, _, _, esperado in casos},
        )

    def test_crear_contrato_con_empresa_rut(self):
        response = self.client.post(
            "/api/contratos/",
            {
                "codigo": "CT-2026-002",
                "nombre": "Mejoramiento de veredas",
                "empresa_rut": self.empresa.rut,
                "fecha_inicio": "2026-02-01",
                "fecha_termino": "2026-11-30",
                "dias_respuesta_ticket": 7,
            },
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        contrato = Contrato.objects.get(codigo="CT-2026-002")
        self.assertEqual(contrato.empresa, self.empresa)
        self.assertEqual(contrato.dias_respuesta_ticket, 7)

    def test_genera_codigo_automatico_para_contratos_nuevos(self):
        ParametroSistema.objects.create(
            clave='CODIGO_CONTRATO_AUTOMATICO', valor='True',
        )
        ParametroSistema.objects.create(
            clave='PLANTILLA_CODIGO_CONTRATO', valor='CT-{YYYY}-{SEQ:3}',
        )
        hoy = timezone.localdate()

        respuesta = self.client.post(
            '/api/contratos/',
            {
                'nombre': 'Contrato automático',
                'empresa_rut': self.empresa.rut,
                'fecha_inicio': hoy.isoformat(),
                'fecha_termino': (hoy + timedelta(days=30)).isoformat(),
            },
            format='json',
        )

        self.assertEqual(respuesta.status_code, status.HTTP_201_CREATED, respuesta.data)
        self.assertEqual(respuesta.data['codigo'], f'CT-{hoy.year}-001')

    def test_generacion_automatica_evita_codigos_manuales_existentes(self):
        ParametroSistema.objects.create(
            clave='CODIGO_CONTRATO_AUTOMATICO', valor='True',
        )
        hoy = timezone.localdate()
        Contrato.objects.create(
            codigo=f'CT-{hoy.year}-001', nombre='Anterior', empresa=self.empresa,
            fecha_inicio=hoy - timedelta(days=60),
            fecha_termino=hoy - timedelta(days=1),
        )

        respuesta = self.client.post(
            '/api/contratos/',
            {
                'nombre': 'Contrato nuevo',
                'empresa_rut': self.empresa.rut,
                'fecha_inicio': hoy.isoformat(),
                'fecha_termino': (hoy + timedelta(days=30)).isoformat(),
            },
            format='json',
        )

        self.assertEqual(respuesta.status_code, status.HTTP_201_CREATED, respuesta.data)
        self.assertEqual(respuesta.data['codigo'], f'CT-{hoy.year}-002')

    def test_exige_codigo_manual_si_la_generacion_esta_desactivada(self):
        hoy = timezone.localdate()

        respuesta = self.client.post(
            '/api/contratos/',
            {
                'nombre': 'Sin código',
                'empresa_rut': self.empresa.rut,
                'fecha_inicio': hoy.isoformat(),
                'fecha_termino': (hoy + timedelta(days=30)).isoformat(),
            },
            format='json',
        )

        self.assertEqual(respuesta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('codigo', respuesta.data)

    def test_solo_quien_tiene_permiso_modifica_contratos_y_ordenes(self):
        hoy = timezone.localdate()
        contrato = Contrato.objects.create(
            codigo='CT-PERMISO', nombre='Permiso', empresa=self.empresa,
            fecha_inicio=hoy, fecha_termino=hoy + timedelta(days=30),
        )
        inspector = Usuario.objects.create_user(
            email='inspector-contratos@test.cl', password='pass',
            nombre='Inspector', rut='22.222.222-2',
            rol=RolUsuario.USUARIO_MUNICIPAL,
        )
        self.client.force_authenticate(user=inspector)
        self.assertEqual(self.client.patch(
            f'/api/contratos/{contrato.codigo}/',
            {'fecha_termino': (hoy + timedelta(days=60)).isoformat()},
            format='json',
        ).status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.post(
            f'/api/contratos/{contrato.pk}/ordenes-compra/',
            {'codigo': 'OC-1', 'monto': '1000', 'fecha': hoy.isoformat()},
            format='json',
        ).status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.post('/api/contratos/', {
            'codigo': 'CT-NUEVO', 'nombre': 'Nuevo', 'empresa_rut': self.empresa.rut,
            'fecha_inicio': (hoy + timedelta(days=31)).isoformat(),
            'fecha_termino': (hoy + timedelta(days=90)).isoformat(),
        }, format='json').status_code, status.HTTP_403_FORBIDDEN)

        inspector.puede_modificar_contratos = True
        inspector.save(update_fields=['puede_modificar_contratos'])
        self.assertEqual(self.client.patch(
            f'/api/contratos/{contrato.codigo}/',
            {'fecha_termino': (hoy + timedelta(days=60)).isoformat()},
            format='json',
        ).status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.post(
            f'/api/contratos/{contrato.pk}/ordenes-compra/',
            {'codigo': 'OC-1', 'monto': '1000', 'fecha': hoy.isoformat()},
            format='json',
        ).status_code, status.HTTP_201_CREATED)

        supervisor = Usuario.objects.create_user(
            email='sup-contratos@test.cl', password='pass',
            nombre='Supervisor', rol=RolUsuario.SUPERVISOR_EMPRESA,
        )
        Supervisor.objects.create(usuario=supervisor, empresa=self.empresa)
        self.client.force_authenticate(user=supervisor)
        self.assertEqual(self.client.patch(
            f'/api/contratos/{contrato.codigo}/',
            {'fecha_termino': (hoy + timedelta(days=70)).isoformat()},
            format='json',
        ).status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.post(
            f'/api/contratos/{contrato.pk}/ordenes-compra/',
            {'codigo': 'OC-2', 'monto': '1000', 'fecha': hoy.isoformat()},
            format='json',
        ).status_code, status.HTTP_403_FORBIDDEN)

    def test_configuracion_de_codigo_queda_visible_para_usuarios_municipales(self):
        self.client.patch(
            '/api/configuracion/',
            {
                'codigo_contrato_automatico': True,
                'plantilla_codigo_contrato': 'CON-{YYYY}-{SEQ:4}',
            },
            format='json',
        )
        inspector = Usuario.objects.create_user(
            email='inspector@test.cl', password='pass', nombre='Inspector',
            rut='22.222.222-2', rol=RolUsuario.USUARIO_MUNICIPAL,
        )
        self.client.force_authenticate(user=inspector)

        respuesta = self.client.get('/api/contratos/configuracion/')

        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        self.assertEqual(
            respuesta.data,
            {'codigo_automatico': True, 'codigo_plantilla': 'CON-{YYYY}-{SEQ:4}'},
        )

    def test_rechaza_plantilla_sin_correlativo(self):
        respuesta = self.client.patch(
            '/api/configuracion/',
            {'plantilla_codigo_contrato': 'CT-{YYYY}'},
            format='json',
        )

        self.assertEqual(respuesta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('plantilla_codigo_contrato', respuesta.data)

    def test_crear_contrato_con_equipo_automatico(self):
        area = Area.objects.create(nombre="Obras")
        u_sup = Usuario.objects.create_user(
            email="sup@test.cl",
            password="pass",
            nombre="Supervisor Juan",
            rut="12.345.678-9",
            rol=RolUsuario.SUPERVISOR_EMPRESA,
        )
        supervisor = Supervisor.objects.create(usuario=u_sup, empresa=self.empresa, area=area)

        response = self.client.post(
            "/api/contratos/",
            {
                "codigo": "CT-2026-003",
                "nombre": "Pavimentación",
                "empresa_rut": self.empresa.rut,
                "fecha_inicio": "2026-01-01",
                "fecha_termino": "2026-12-31",
                "dias_respuesta_ticket": 5,
            },
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        contrato = Contrato.objects.get(codigo="CT-2026-003")
        self.assertEqual(response.data["supervisores_empresa"][0]["id"], supervisor.id)
        self.assertNotIn("supervisor_id", response.data)

    def test_no_permite_dos_contratos_vigentes_misma_empresa(self):
        hoy = timezone.localdate()
        # Primer contrato vigente
        Contrato.objects.create(
            codigo="CT-VIGENTE-1",
            nombre="Contrato Vigente 1",
            empresa=self.empresa,
            fecha_inicio=hoy - timedelta(days=10),
            fecha_termino=hoy + timedelta(days=50),
            activo=True,
        )

        # Intento de crear segundo contrato vigente para la misma empresa
        response = self.client.post(
            "/api/contratos/",
            {
                "codigo": "CT-VIGENTE-2",
                "activo": True,
                "nombre": "Contrato Vigente 2",
                "empresa_rut": self.empresa.rut,
                "fecha_inicio": hoy.isoformat(),
                "fecha_termino": (hoy + timedelta(days=60)).isoformat(),
                "dias_respuesta_ticket": 5,
            },
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("empresa", response.data)
        self.assertIn("ya cuenta con un contrato vigente", str(response.data["empresa"]))

    def test_permite_crear_contrato_si_anterior_esta_terminado(self):
        hoy = timezone.localdate()
        # Contrato anterior ya terminado (fecha_termino pasada)
        Contrato.objects.create(
            codigo="CT-TERMINADO-1",
            nombre="Contrato Viejo Terminado",
            empresa=self.empresa,
            fecha_inicio=hoy - timedelta(days=100),
            fecha_termino=hoy - timedelta(days=10),
            activo=True,
        )

        # Crear nuevo contrato vigente
        response = self.client.post(
            "/api/contratos/",
            {
                "codigo": "CT-NUEVO-1",
                "nombre": "Nuevo Contrato Vigente",
                "empresa_rut": self.empresa.rut,
                "fecha_inicio": hoy.isoformat(),
                "fecha_termino": (hoy + timedelta(days=90)).isoformat(),
                "dias_respuesta_ticket": 5,
            },
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_supervisor_ve_contratos_de_toda_su_empresa(self):
        area = Area.objects.create(nombre="Obras")
        u_sup1 = Usuario.objects.create_user(
            email="sup1@test.cl", password="pass", nombre="Sup 1", rut="11.111.111-2", rol=RolUsuario.SUPERVISOR_EMPRESA
        )
        sup1 = Supervisor.objects.create(usuario=u_sup1, empresa=self.empresa, area=area)

        u_sup2 = Usuario.objects.create_user(
            email="sup2@test.cl", password="pass", nombre="Sup 2", rut="22.222.222-3", rol=RolUsuario.SUPERVISOR_EMPRESA
        )
        sup2 = Supervisor.objects.create(usuario=u_sup2, empresa=self.empresa, area=area)

        c1 = Contrato.objects.create(
            codigo="CT-SUP1", nombre="Contrato Sup 1", empresa=self.empresa,
             fecha_inicio=date(2026, 1, 1), fecha_termino=date(2026, 12, 31)
        )
        c2 = Contrato.objects.create(
            codigo="CT-SUP2", nombre="Contrato Sup 2", empresa=self.empresa,
             fecha_inicio=date(2026, 1, 1), fecha_termino=date(2026, 12, 31)
        )

        # Autenticar como sup1
        self.client.force_authenticate(user=u_sup1)
        response = self.client.get("/api/contratos/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        codigos = [c["codigo"] for c in response.data]
        self.assertIn("CT-SUP1", codigos)
        self.assertIn("CT-SUP2", codigos)
