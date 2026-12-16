from datetime import date, datetime, timedelta
from tempfile import TemporaryDirectory
from django.core import mail
from django.test import TestCase, override_settings
from django.utils import timezone
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from rest_framework.test import APIClient
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError

from configuracion.models import Area, ParametroSistema, Prioridad, RegistroConfiguracion
from contratos.models import Empresa, Supervisor, Contrato
from usuarios.models import Usuario, RolUsuario
from .models import (
    Ticket,
    TicketActuacion,
    TicketAdjunto,
    EstadoTicket,
    TipoActuacion,
    TipoAdjunto,
    Notificacion,
)
from .servicios import (
    calcular_fecha_vencimiento,
    calcular_dias_restantes,
    generar_codigo_ticket,
    crear_ticket_servicio,
    hoy_en_chile,
    notificar_evento_servicio,
    registrar_actuacion_servicio,
)


class ArchivosTemporalesMixin:
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        directorio = cls.enterClassContext(TemporaryDirectory())
        cls.enterClassContext(override_settings(MEDIA_ROOT=directorio))
        cls.enterClassContext(
            override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
        )


class ServiciosTicketsTestCase(ArchivosTemporalesMixin, TestCase):
    def setUp(self):
        self.area = Area.objects.create(nombre="Obras Municipales")
        self.prioridad_5d = Prioridad.objects.create(nombre="Normal", dias_habiles=5, orden=4)
        self.prioridad_1d = Prioridad.objects.create(nombre="Urgente", dias_habiles=1, orden=1)

        self.admin = Usuario.objects.create_user(
            email="admin@test.cl",
            password="pass",
            nombre="Admin",
            rut="11111111-1",
            rol=RolUsuario.ADMINISTRADOR,
            puede_dar_conformidad=True,
            puede_reabrir=True,
        )
        self.inspector = Usuario.objects.create_user(
            email="inspector@test.cl",
            password="pass",
            nombre="Inspector",
            rut="22222222-2",
            rol=RolUsuario.USUARIO_MUNICIPAL,
            area=self.area,
            puede_dar_conformidad=False,
            puede_reabrir=False,
        )
        self.empresa = Empresa.objects.create(
            rut="76123456-7",
            nombre="Constructora Test SpA",
            email_contacto="contacto@test.cl",
        )
        self.usuario_sup = Usuario.objects.create_user(
            email="sup@test.cl",
            password="pass",
            nombre="Supervisor Empresa",
            rut="33333333-3",
            rol=RolUsuario.SUPERVISOR_EMPRESA,
            puede_dar_conformidad=False,
            puede_reabrir=False,
        )
        self.supervisor = Supervisor.objects.create(
            usuario=self.usuario_sup,
            empresa=self.empresa,
            area=self.area,
        )

    def test_calcular_fecha_vencimiento(self):
        inicio = date(2026, 10, 2)
        vencimiento = calcular_fecha_vencimiento(inicio, 1)
        self.assertEqual(vencimiento, date(2026, 10, 5))

        vencimiento_5 = calcular_fecha_vencimiento(inicio, 5)
        self.assertEqual(vencimiento_5, date(2026, 10, 9))

    def test_calcular_dias_restantes(self):
        hoy = date(2026, 10, 5)
        vence = date(2026, 10, 8)
        self.assertEqual(calcular_dias_restantes(vence, base=hoy), 3)

        pasado = date(2026, 10, 1)
        self.assertEqual(calcular_dias_restantes(pasado, base=hoy), -2)

    def test_generar_codigo_ticket(self):
        codigo1, num1, anio1 = generar_codigo_ticket(anio=2026)
        self.assertEqual(codigo1, "FIS-2026-0001")
        self.assertEqual(num1, 1)

    def test_creacion_ticket_servicio(self):
        foto_mock = SimpleUploadedFile("foto.jpg", b"\xff\xd8\xff\xe0contenido", content_type="image/jpeg")
        ticket = crear_ticket_servicio(
            creador=self.inspector,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad_5d,
            descripcion="Falta señalética de seguridad en obra",
            fecha_observacion=date(2026, 10, 5),
            archivos_adjuntos=[foto_mock],
        )

        self.assertEqual(ticket.codigo, "FIS-2026-0001")
        self.assertEqual(ticket.estado, EstadoTicket.ABIERTO)
        self.assertEqual(ticket.plazo_dias_habiles, 5)
        self.assertEqual(ticket.adjuntos.count(), 1)
        self.assertEqual(ticket.actuaciones.count(), 1)

    def test_correo_por_evento_usa_el_tipo_como_titulo(self):
        with self.captureOnCommitCallbacks(execute=True):
            ticket = crear_ticket_servicio(
                creador=self.inspector,
                empresa=self.empresa,
                area=self.area,
                supervisor=self.supervisor,
                prioridad=self.prioridad_5d,
                descripcion="Observación inicial",
                fecha_observacion=date(2026, 10, 5),
            )
        mail.outbox.clear()

        casos = {
            TipoActuacion.CREACION: "Nuevo ticket creado",
            TipoActuacion.COMENTARIO: "Nuevo comentario",
            TipoActuacion.OBSERVACION: "Nueva observación adicional",
            TipoActuacion.RESPUESTA_EMPRESA: "Respuesta de la empresa",
            TipoActuacion.SOLICITUD_SUBSANACION: "Solicitud de nueva subsanación",
            TipoActuacion.NOTIFICACION: "Notificación del ticket",
            TipoActuacion.RECORDATORIO: "Recordatorio de vencimiento",
            TipoActuacion.CAMBIO_ESTADO: "Cambio de estado del ticket",
            TipoActuacion.VENCIMIENTO: "Plazo de respuesta vencido",
            TipoActuacion.CONFORMIDAD: "Declaración de conformidad",
            TipoActuacion.CIERRE: "Ticket cerrado",
            TipoActuacion.REAPERTURA: "Ticket reabierto",
            TipoActuacion.EDICION: "Ticket editado",
        }
        for tipo, titulo in casos.items():
            with self.captureOnCommitCallbacks(execute=True):
                notificar_evento_servicio(ticket, tipo, "Detalle de prueba", actor=self.admin)
            mensaje = mail.outbox[-1]
            self.assertEqual(
                mensaje.subject,
                f"[{ticket.codigo}] {titulo} - Municipalidad de Nacimiento",
            )
            html = next(
                alternativa.content
                for alternativa in mensaje.alternatives
                if alternativa.mimetype == "text/html"
            )
            self.assertIn(f">{titulo}</h1>", html)
            self.assertNotIn("Tipo de evento:", html)

    def test_rechaza_descripcion_demasiado_larga(self):
        with self.assertRaises(ValidationError):
            crear_ticket_servicio(
                creador=self.inspector,
                empresa=self.empresa,
                area=self.area,
                prioridad=self.prioridad_5d,
                descripcion="x" * 2001,
                fecha_observacion=date(2026, 10, 5),
            )

    def test_rechaza_actuacion_demasiado_larga(self):
        ticket = crear_ticket_servicio(
            creador=self.inspector,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad_5d,
            descripcion="Observación inicial",
            fecha_observacion=date(2026, 10, 5),
        )

        with self.assertRaises(ValidationError):
            registrar_actuacion_servicio(
                ticket=ticket,
                usuario=self.usuario_sup,
                tipo="respuesta",
                texto="x" * 2001,
            )

    def test_supervisor_responde_ticket(self):
        ticket = crear_ticket_servicio(
            creador=self.inspector,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad_5d,
            descripcion="Observación inicial",
            fecha_observacion=date(2026, 10, 5),
        )

        act = registrar_actuacion_servicio(
            ticket=ticket,
            usuario=self.usuario_sup,
            tipo="respuesta",
            texto="Se instaló la señalética requerida",
        )

        ticket.refresh_from_db()
        self.assertEqual(ticket.estado, EstadoTicket.RESPONDIDO)
        self.assertEqual(act.estado_nuevo, EstadoTicket.RESPONDIDO)

    def _ticket_respondido(self, fecha_observacion=None):
        ticket = crear_ticket_servicio(
            creador=self.inspector,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad_5d,
            descripcion="Observación inicial",
            fecha_observacion=fecha_observacion or hoy_en_chile(),
        )
        registrar_actuacion_servicio(
            ticket=ticket,
            usuario=self.usuario_sup,
            tipo="respuesta",
            texto="Se instaló la señalética requerida",
        )
        ticket.refresh_from_db()
        return ticket

    def test_solicitud_subsanacion_en_ticket_vencido_exige_nuevo_plazo(self):
        ticket = self._ticket_respondido(hoy_en_chile() - timedelta(days=10))

        with self.assertRaises(ValidationError) as contexto:
            registrar_actuacion_servicio(
                ticket=ticket,
                usuario=self.inspector,
                tipo="solicitud_subsanacion",
                texto="Falta reponer la señalética retirada.",
            )

        self.assertIn('dias_postergacion', contexto.exception.detail)
        ticket.refresh_from_db()
        self.assertEqual(ticket.estado, EstadoTicket.RESPONDIDO)

    def test_solicitud_subsanacion_en_ticket_vencido_actualiza_plazo(self):
        ticket = self._ticket_respondido(hoy_en_chile() - timedelta(days=10))
        vencimiento_anterior = ticket.fecha_vencimiento
        hoy = hoy_en_chile()

        actuacion = registrar_actuacion_servicio(
            ticket=ticket,
            usuario=self.inspector,
            tipo="solicitud_subsanacion",
            texto="Falta reponer la señalética retirada.",
            dias_postergacion=3,
        )

        ticket.refresh_from_db()
        self.assertEqual(ticket.estado, EstadoTicket.REQUIERE_NUEVA_SUBSANACION)
        self.assertEqual(ticket.fecha_vencimiento_original, vencimiento_anterior)
        self.assertEqual(
            ticket.fecha_vencimiento,
            calcular_fecha_vencimiento(hoy, 3),
        )
        self.assertIn('Plazo extendido: 3 días hábiles', actuacion.contenido)
        self.assertIn('Nuevo vencimiento', actuacion.contenido)

    def test_solicitud_subsanacion_sin_vencer_puede_omitir_plazo(self):
        ticket = self._ticket_respondido()
        vencimiento_anterior = ticket.fecha_vencimiento

        registrar_actuacion_servicio(
            ticket=ticket,
            usuario=self.inspector,
            tipo="solicitud_subsanacion",
            texto="Aún falta la documentación de respaldo.",
        )

        ticket.refresh_from_db()
        self.assertEqual(ticket.estado, EstadoTicket.REQUIERE_NUEVA_SUBSANACION)
        self.assertEqual(ticket.fecha_vencimiento, vencimiento_anterior)
        self.assertIsNone(ticket.fecha_vencimiento_original)

    def test_postergacion_respeta_el_maximo_de_dias(self):
        ticket = self._ticket_respondido(hoy_en_chile() - timedelta(days=10))

        with self.assertRaises(ValidationError) as contexto:
            registrar_actuacion_servicio(
                ticket=ticket,
                usuario=self.inspector,
                tipo="solicitud_subsanacion",
                texto="Falta reponer la señalética.",
                dias_postergacion=self.prioridad_5d.dias_habiles + 1,
            )

        self.assertIn('dias_postergacion', contexto.exception.detail)

    def test_postergaciones_sucesivas_conservan_la_fecha_original(self):
        ticket = self._ticket_respondido(hoy_en_chile() - timedelta(days=10))
        original = ticket.fecha_vencimiento

        registrar_actuacion_servicio(
            ticket=ticket,
            usuario=self.inspector,
            tipo="solicitud_subsanacion",
            texto="Primera revisión incompleta.",
            dias_postergacion=2,
        )
        registrar_actuacion_servicio(
            ticket=ticket,
            usuario=self.usuario_sup,
            tipo="respuesta",
            texto="Se corrigió lo indicado.",
        )
        registrar_actuacion_servicio(
            ticket=ticket,
            usuario=self.inspector,
            tipo="solicitud_subsanacion",
            texto="Falta un antecedente.",
            dias_postergacion=5,
        )

        ticket.refresh_from_db()
        self.assertEqual(ticket.fecha_vencimiento_original, original)
        self.assertEqual(
            ticket.fecha_vencimiento,
            calcular_fecha_vencimiento(hoy_en_chile(), 5),
        )

    def test_supervisor_no_puede_dar_conformidad_ni_cerrar(self):
        ticket = crear_ticket_servicio(
            creador=self.inspector,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad_5d,
            descripcion="Observación",
            fecha_observacion=date(2026, 10, 5),
        )

        with self.assertRaises(PermissionDenied):
            registrar_actuacion_servicio(
                ticket=ticket,
                usuario=self.usuario_sup,
                tipo="conformidad",
                texto="Doy conformidad de mi propio trabajo",
            )

        with self.assertRaises(PermissionDenied):
            registrar_actuacion_servicio(
                ticket=ticket,
                usuario=self.usuario_sup,
                tipo="cierre",
                texto="Cierro el ticket",
            )

    def test_flujo_completo_hasta_cierre_y_reapertura(self):
        ticket = crear_ticket_servicio(
            creador=self.inspector,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad_5d,
            descripcion="Observación para flujo",
            fecha_observacion=date(2026, 10, 5),
        )

        registrar_actuacion_servicio(
            ticket=ticket,
            usuario=self.usuario_sup,
            tipo="respuesta",
            texto="Reparación efectuada",
        )

        registrar_actuacion_servicio(
            ticket=ticket,
            usuario=self.admin,
            tipo="conformidad",
            texto="Inspección en terreno conforme a especificaciones",
        )
        ticket.refresh_from_db()
        self.assertEqual(ticket.estado, EstadoTicket.SUBSANADO_CONFORME)
        self.assertIsNotNone(ticket.fecha_subsanado)

        registrar_actuacion_servicio(
            ticket=ticket,
            usuario=self.admin,
            tipo="cierre",
            texto="Ticket cerrado formalmente",
        )
        ticket.refresh_from_db()
        self.assertEqual(ticket.estado, EstadoTicket.CERRADO)
        self.assertIsNotNone(ticket.fecha_cierre)

        with self.assertRaises(PermissionDenied):
            registrar_actuacion_servicio(
                ticket=ticket,
                usuario=self.inspector,
                tipo="reapertura",
                texto="Reabrir por fallas",
            )

        registrar_actuacion_servicio(
            ticket=ticket,
            usuario=self.admin,
            tipo="reapertura",
            texto="El asfalto cedió a los 3 días",
        )
        ticket.refresh_from_db()
        self.assertEqual(ticket.estado, EstadoTicket.REQUIERE_NUEVA_SUBSANACION)
        self.assertIsNone(ticket.fecha_cierre)


class APITicketsTestCase(ArchivosTemporalesMixin, TestCase):
    def setUp(self):
        self.client = APIClient()
        self.area = Area.objects.create(nombre="Obras Municipales")
        self.prioridad = Prioridad.objects.create(nombre="Normal", dias_habiles=5, orden=4)

        self.admin = Usuario.objects.create_user(
            email="admin@test.cl",
            password="pass",
            nombre="Admin",
            rut="11.111.111-1",
            rol=RolUsuario.ADMINISTRADOR,
            puede_dar_conformidad=True,
            puede_reabrir=True,
            is_staff=True,
        )
        self.empresa = Empresa.objects.create(
            rut="76.123.456-7",
            nombre="Constructora Los Andes SpA",
            email_contacto="contacto@losandes.cl",
        )
        self.contrato = Contrato.objects.create(
            codigo="CT-2024-018",
            nombre="Mantención de Vías Urbanas",
            empresa=self.empresa,
            fecha_inicio=date(2026, 1, 1),
            fecha_termino=date(2026, 12, 31),
            dias_respuesta_ticket=5,
        )
        self.usuario_sup = Usuario.objects.create_user(
            email="sup@losandes.cl",
            password="pass",
            nombre="Patricia Muñoz",
            rut="9.876.543-2",
            rol=RolUsuario.SUPERVISOR_EMPRESA,
            puede_dar_conformidad=False,
            puede_reabrir=False,
        )
        self.supervisor = Supervisor.objects.create(
            usuario=self.usuario_sup,
            empresa=self.empresa,
            area=self.area,
        )

        # Crear un ticket para pruebas de endpoints
        self.ticket = crear_ticket_servicio(
            creador=self.admin,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad,
            contrato=self.contrato,
            descripcion="Bache profundo en pavimento",
            fecha_observacion=date(2026, 10, 5),
            direccion="Calle Prat 123",
            sector="Centro",
        )

    def _respuestas_para_filtro(self):
        for ticket in Ticket.objects.filter(supervisor=self.supervisor):
            estado = ticket.estado
            registrar_actuacion_servicio(ticket, self.usuario_sup, 'respuesta', 'Respuesta para seguimiento')
            if estado != EstadoTicket.ABIERTO:
                Ticket.objects.filter(pk=ticket.pk).update(estado=estado)

    def test_listar_tickets(self):
        self.client.force_authenticate(user=self.admin)
        response = self.client.get('/api/tickets/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        primer_ticket = response.data['results'][0]
        self.assertEqual(primer_ticket['codigo'], self.ticket.codigo)
        self.assertEqual(primer_ticket['empresa']['nombre'], "Constructora Los Andes SpA")

    def test_listar_tickets_filtrado_por_contrato(self):
        self.client.force_authenticate(user=self.admin)
        otro_contrato = Contrato.objects.create(
            codigo="CT-2025-999",
            nombre="Otro Contrato Distinto",
            empresa=self.empresa,
            fecha_inicio=date(2025, 1, 1),
            fecha_termino=date(2025, 12, 31),
        )
        crear_ticket_servicio(
            creador=self.admin,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad,
            contrato=otro_contrato,
            descripcion="Incidencia en otro contrato",
            fecha_observacion=date(2026, 10, 6),
        )

        # Filtrar por el primer contrato: solo debe retornar el primer ticket
        response = self.client.get(f'/api/tickets/?contrato={self.contrato.codigo}')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['codigo'], self.ticket.codigo)

        # Filtrar por el segundo contrato: solo debe retornar el segundo ticket
        response_otro = self.client.get(f'/api/tickets/?contrato={otro_contrato.codigo}')
        self.assertEqual(response_otro.status_code, status.HTTP_200_OK)
        self.assertEqual(response_otro.data['count'], 1)
        self.assertEqual(response_otro.data['results'][0]['contrato'], otro_contrato.codigo)

    def test_detalle_ticket_por_codigo(self):
        self.client.force_authenticate(user=self.admin)
        response = self.client.get(f'/api/tickets/{self.ticket.codigo}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['codigo'], self.ticket.codigo)
        self.assertEqual(len(response.data['actuaciones']), 1)

    def test_detalle_ticket_incluye_detalle_del_contrato(self):
        self.client.force_authenticate(user=self.admin)
        response = self.client.get(f'/api/tickets/{self.ticket.codigo}/')
        contrato = response.data['contrato_detalle']
        self.assertEqual(contrato['codigo'], 'CT-2024-018')
        self.assertEqual(contrato['empresa_nombre'], 'Constructora Los Andes SpA')
        self.assertEqual(contrato['ordenes_compra'], [])

        self.ticket.contrato = None
        self.ticket.save(update_fields=['contrato'])
        response = self.client.get(f'/api/tickets/{self.ticket.codigo}/')
        self.assertIsNone(response.data['contrato_detalle'])

    def test_detalle_ticket_devuelve_fotos_con_ruta_relativa(self):
        TicketAdjunto.objects.create(
            ticket=self.ticket,
            subido_por=self.admin,
            nombre_archivo="foto.jpg",
            archivo=SimpleUploadedFile(
                "foto.jpg", b"contenido", content_type="image/jpeg"
            ),
        )
        self.client.force_authenticate(user=self.admin)
        response = self.client.get(f'/api/tickets/{self.ticket.codigo}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['fotos'][0]['archivo'].startswith('/media/'))

    def test_detalle_ticket_separa_fotos_y_antecedentes(self):
        TicketAdjunto.objects.create(
            ticket=self.ticket,
            subido_por=self.admin,
            nombre_archivo="foto.jpg",
            archivo=SimpleUploadedFile(
                "foto.jpg", b"contenido", content_type="image/jpeg"
            ),
        )
        TicketAdjunto.objects.create(
            ticket=self.ticket,
            subido_por=self.admin,
            tipo=TipoAdjunto.DOCUMENTO,
            nombre_archivo="informe.pdf",
            archivo=SimpleUploadedFile(
                "informe.pdf", b"%PDF-1.4", content_type="application/pdf"
            ),
        )

        self.client.force_authenticate(user=self.admin)
        response = self.client.get(f'/api/tickets/{self.ticket.codigo}/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data['fotos']), 1)
        self.assertEqual(response.data['fotos'][0]['nombre_original'], 'foto.jpg')
        self.assertEqual(len(response.data['adjuntos']), 1)
        self.assertEqual(response.data['adjuntos'][0]['nombre_original'], 'informe.pdf')
        self.assertEqual(response.data['adjuntos'][0]['tipo'], TipoAdjunto.DOCUMENTO)

    def test_responsable_automatico_e_inspector_asignado_por_admin(self):
        inspector = Usuario.objects.create_user(
            email="inspector@test.cl", password="pass", nombre="Inspectora",
            rut="22.222.222-2", rol=RolUsuario.USUARIO_MUNICIPAL, area=self.area,
        )
        ticket_inspector = crear_ticket_servicio(
            creador=inspector, empresa=self.empresa, area=self.area,
            prioridad=self.prioridad, contrato=self.contrato,
            descripcion="Creado por inspector", fecha_observacion=date(2026, 10, 5),
            direccion="Calle Uno 1",
        )
        self.assertEqual(ticket_inspector.responsable, inspector)

        ticket_admin = crear_ticket_servicio(
            creador=self.admin, empresa=self.empresa, area=self.area,
            prioridad=self.prioridad, contrato=self.contrato,
            responsable=inspector, descripcion="Asignado por admin",
            fecha_observacion=date(2026, 10, 5), direccion="Calle Dos 2",
        )
        self.assertEqual(ticket_admin.responsable, inspector)

        ticket_sin_inspector = crear_ticket_servicio(
            creador=self.admin, empresa=self.empresa, area=self.area,
            prioridad=self.prioridad, contrato=self.contrato,
            descripcion="Sin inspector", fecha_observacion=date(2026, 10, 5),
            direccion="Calle Tres 3",
        )
        self.assertEqual(ticket_sin_inspector.responsable, self.admin)

    def test_rechaza_responsable_de_otra_area(self):
        otra_area = Area.objects.create(nombre="Tránsito")
        inspector = Usuario.objects.create_user(
            email="transito@test.cl", password="pass", nombre="Inspector Tránsito",
            rut="33.333.333-3", rol=RolUsuario.USUARIO_MUNICIPAL, area=otra_area,
        )
        with self.assertRaises(ValidationError):
            crear_ticket_servicio(
                creador=self.admin, empresa=self.empresa, area=self.area,
                prioridad=self.prioridad, contrato=self.contrato,
                responsable=inspector, descripcion="Área incorrecta",
                fecha_observacion=date(2026, 10, 5), direccion="Calle Cuatro 4",
            )

    def test_crear_ticket_endpoint(self):
        self.client.force_authenticate(user=self.admin)
        payload = {
            "empresa_rut": "76.123.456-7",
            "supervisor_rut": "9.876.543-2",
            "contrato": "CT-2024-018",
            "area": "Obras Municipales",
            "prioridad": "NORMAL",
            "fecha_observacion": "2026-10-06",
            "descripcion": "Falta de tapas de cámaras en vereda",
            "direccion": "Av. Principal 456",
            "sector": "Villa Alegre",
        }
        response = self.client.post('/api/tickets/', payload)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['codigo'], 'FIS-2026-0002')
        self.assertEqual(response.data['estado'], EstadoTicket.ABIERTO)

    def test_crear_ticket_endpoint_asigna_inspector_responsable(self):
        inspector = Usuario.objects.create_user(
            email="inspector-endpoint@test.cl", password="pass", nombre="Inspectora",
            rut="44.444.444-4", rol=RolUsuario.USUARIO_MUNICIPAL, area=self.area,
        )
        self.client.force_authenticate(user=self.admin)
        response = self.client.post('/api/tickets/', {
            "empresa_rut": "76.123.456-7",
            "supervisor_rut": "9.876.543-2",
            "contrato": "CT-2024-018",
            "area": "Obras Municipales",
            "prioridad": "NORMAL",
            "fecha_observacion": "2026-10-06",
            "descripcion": "Falta de tapas de cámaras en vereda",
            "direccion": "Av. Principal 456",
            "responsable_id": inspector.id,
        })
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['responsable']['id'], inspector.id)
        self.assertEqual(Ticket.objects.get(pk=response.data['id']).responsable, inspector)

    def test_crear_ticket_rechaza_direccion_vacia(self):
        self.client.force_authenticate(user=self.admin)
        payload = {
            "empresa_rut": "76.123.456-7",
            "supervisor_rut": "9.876.543-2",
            "contrato": "CT-2024-018",
            "area": "Obras Municipales",
            "prioridad": "NORMAL",
            "fecha_observacion": "2026-10-06",
            "descripcion": "Falta de tapas de cámaras en vereda",
            "direccion": "  ",
        }

        tickets_previos = Ticket.objects.count()

        response = self.client.post('/api/tickets/', payload)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("direccion", response.data)
        self.assertEqual(Ticket.objects.count(), tickets_previos)

    def test_crear_ticket_guarda_coordenadas(self):
        self.client.force_authenticate(user=self.admin)
        payload = {
            "empresa_rut": "76.123.456-7",
            "supervisor_rut": "9.876.543-2",
            "contrato": "CT-2024-018",
            "area": "Obras Municipales",
            "prioridad": "NORMAL",
            "fecha_observacion": "2026-10-06",
            "descripcion": "Falta de tapas de cámaras en vereda",
            "direccion": "Av. Principal 456",
            "latitud": "-33.4421400",
            "longitud": "-70.6534000",
        }

        response = self.client.post('/api/tickets/', payload)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data['coordenadas'].startswith('-33.44214'))
        ticket = Ticket.objects.get(codigo=response.data['codigo'])
        self.assertIsNotNone(ticket.latitud)
        self.assertIsNotNone(ticket.longitud)

    def test_crear_ticket_clasifica_fotos_y_antecedentes(self):
        self.client.force_authenticate(user=self.admin)
        foto = SimpleUploadedFile("foto.jpg", b"\xff\xd8\xff\xe0contenido", content_type="image/jpeg")
        documento = SimpleUploadedFile(
            "informe.pdf", b"%PDF-1.4\ncontenido", content_type="application/pdf"
        )
        payload = {
            "empresa_rut": "76.123.456-7",
            "supervisor_rut": "9.876.543-2",
            "contrato": "CT-2024-018",
            "area": "Obras Municipales",
            "prioridad": "NORMAL",
            "fecha_observacion": "2026-10-06",
            "descripcion": "Falta de tapas de cámaras en vereda",
            "direccion": "Av. Principal 456",
            "fotos": [foto],
            "adjuntos": [documento],
        }

        response = self.client.post('/api/tickets/', payload, format='multipart')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(len(response.data['fotos']), 1)
        self.assertEqual(len(response.data['adjuntos']), 1)
        self.assertEqual(response.data['adjuntos'][0]['tipo'], TipoAdjunto.DOCUMENTO)

    def test_crear_ticket_rechaza_empresa_inactiva(self):
        self.empresa.activo = False
        self.empresa.save(update_fields=["activo"])
        self.client.force_authenticate(user=self.admin)
        payload = {
            "empresa_rut": "76.123.456-7",
            "supervisor_rut": "9.876.543-2",
            "contrato": "CT-2024-018",
            "area": "Obras Municipales",
            "prioridad": "NORMAL",
            "fecha_observacion": "2026-10-06",
            "descripcion": "Empresa inactiva",
            "direccion": "Av. Principal 456",
            "sector": "Villa Alegre",
        }

        response = self.client.post('/api/tickets/', payload)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["empresa_rut"], "La empresa está inactiva.")

    def test_actuaciones_respuesta_supervisor(self):
        self.client.force_authenticate(user=self.usuario_sup)
        payload = {
            "tipo": "RESPUESTA",
            "texto": "Se procedió con el bacheo asfáltico en caliente.",
        }
        response = self.client.post(f'/api/tickets/{self.ticket.codigo}/actuaciones/', payload)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.estado, EstadoTicket.RESPONDIDO)

    def test_solicitud_subsanacion_api_posterga_ticket_vencido(self):
        Ticket.objects.filter(pk=self.ticket.pk).update(
            fecha_vencimiento=hoy_en_chile() - timedelta(days=1),
        )
        self.ticket.refresh_from_db()
        vencimiento_anterior = self.ticket.fecha_vencimiento
        self.client.force_authenticate(user=self.usuario_sup)
        self.client.post(
            f'/api/tickets/{self.ticket.codigo}/actuaciones/',
            {"tipo": "RESPUESTA", "texto": "Se ejecutaron las obras."},
        )

        self.client.force_authenticate(user=self.admin)
        respuesta = self.client.post(
            f'/api/tickets/{self.ticket.codigo}/actuaciones/',
            {
                "tipo": "SOLICITUD_SUBSANACION",
                "texto": "Falta reponer la señalética.",
                "dias_postergacion": 3,
            },
        )

        self.assertEqual(respuesta.status_code, status.HTTP_201_CREATED)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.estado, EstadoTicket.REQUIERE_NUEVA_SUBSANACION)
        self.assertEqual(self.ticket.fecha_vencimiento_original, vencimiento_anterior)
        self.assertEqual(
            self.ticket.fecha_vencimiento,
            calcular_fecha_vencimiento(hoy_en_chile(), 3),
        )
        self.assertIn('Plazo extendido: 3 días hábiles', respuesta.data['texto'])

    def test_solicitud_subsanacion_api_rechaza_vencido_sin_plazo(self):
        Ticket.objects.filter(pk=self.ticket.pk).update(
            fecha_vencimiento=hoy_en_chile() - timedelta(days=1),
        )
        self.client.force_authenticate(user=self.usuario_sup)
        self.client.post(
            f'/api/tickets/{self.ticket.codigo}/actuaciones/',
            {"tipo": "RESPUESTA", "texto": "Se ejecutaron las obras."},
        )

        self.client.force_authenticate(user=self.admin)
        respuesta = self.client.post(
            f'/api/tickets/{self.ticket.codigo}/actuaciones/',
            {"tipo": "SOLICITUD_SUBSANACION", "texto": "Falta reponer la señalética."},
        )

        self.assertEqual(respuesta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('dias_postergacion', respuesta.data)

    def test_actuacion_rechaza_texto_demasiado_largo(self):
        self.client.force_authenticate(user=self.usuario_sup)
        response = self.client.post(
            f'/api/tickets/{self.ticket.codigo}/actuaciones/',
            {"tipo": "RESPUESTA", "texto": "x" * 2001},
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('detail', response.data)

    def test_conformidad_y_cierre_endpoints(self):
        # 1. Supervisor responde
        self.client.force_authenticate(user=self.usuario_sup)
        self.client.post(f'/api/tickets/{self.ticket.codigo}/actuaciones/', {"tipo": "RESPUESTA", "texto": "Reparado"})

        # 2. Admin otorga conformidad
        self.client.force_authenticate(user=self.admin)
        conf_resp = self.client.post(f'/api/tickets/{self.ticket.codigo}/conformidad/', {"texto": "Conforme en terreno"})
        self.assertEqual(conf_resp.status_code, status.HTTP_200_OK)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.estado, EstadoTicket.SUBSANADO_CONFORME)

        # 3. Admin cierra
        close_resp = self.client.post(f'/api/tickets/{self.ticket.codigo}/cerrar/', {"texto": "Cierre definitivo"})
        self.assertEqual(close_resp.status_code, status.HTTP_200_OK)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.estado, EstadoTicket.CERRADO)

    def test_dashboard_endpoint(self):
        self.client.force_authenticate(user=self.admin)
        response = self.client.get('/api/dashboard/?period=30')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("total", response.data)
        self.assertIn("por_estado", response.data)
        self.assertIn("segmentos", response.data)
        self.assertIn("proximos_vencer", response.data)

    def test_resumen_aplica_fechas_y_supervisor_del_dashboard(self):
        otro_supervisor_usuario = Usuario.objects.create_user(
            email="sup2@losandes.cl",
            password="pass",
            nombre="Carlos Herrera",
            rut="8.765.432-1",
            rol=RolUsuario.SUPERVISOR_EMPRESA,
        )
        otro_supervisor = Supervisor.objects.create(
            usuario=otro_supervisor_usuario,
            empresa=self.empresa,
            area=self.area,
        )
        ticket_otro_supervisor = crear_ticket_servicio(
            creador=self.admin,
            empresa=self.empresa,
            area=self.area,
            supervisor=otro_supervisor,
            prioridad=self.prioridad,
            descripcion="Otro supervisor en el mismo periodo",
            fecha_observacion=date(2026, 10, 6),
        )
        ticket_fuera = crear_ticket_servicio(
            creador=self.admin,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad,
            descripcion="Mismo supervisor fuera del periodo",
            fecha_observacion=date(2025, 12, 1),
        )
        for ticket, creado in (
            (self.ticket, datetime(2026, 10, 5)),
            (ticket_otro_supervisor, datetime(2026, 10, 6)),
            (ticket_fuera, datetime(2025, 12, 1)),
        ):
            Ticket.objects.filter(pk=ticket.pk).update(
                fecha_creacion=timezone.make_aware(creado)
            )

        self._respuestas_para_filtro()
        self.client.force_authenticate(user=self.admin)
        response = self.client.get(
            '/api/tickets/resumen/',
            {
                'fecha_desde': '2026-10-01',
                'supervisor': self.usuario_sup.rut,
            },
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['total'], 1)
        self.assertEqual(response.data['por_estado'][EstadoTicket.RESPONDIDO], 1)

    def test_resumen_cuenta_vencidos_por_fecha_incluso_respondidos(self):
        vencido = crear_ticket_servicio(
            creador=self.admin,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad,
            descripcion="Fuera de plazo con respuesta",
            fecha_observacion=date(2026, 10, 5),
        )
        Ticket.objects.filter(pk=vencido.pk).update(
            estado=EstadoTicket.RESPONDIDO,
            fecha_vencimiento=hoy_en_chile() - timedelta(days=1),
        )

        self.client.force_authenticate(user=self.admin)
        response = self.client.get('/api/tickets/resumen/', {'estado': 'RESPONDIDO'})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['vencidos'], 1)
        self.assertEqual(response.data['por_estado'][EstadoTicket.VENCIDO], 0)

    def test_resumen_todo_el_periodo_omite_la_ventana_de_30_dias(self):
        antiguo = crear_ticket_servicio(
            creador=self.admin,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad,
            descripcion="Ticket antiguo",
            fecha_observacion=date(2025, 1, 2),
        )
        Ticket.objects.filter(pk=antiguo.pk).update(
            fecha_creacion=timezone.make_aware(datetime(2025, 1, 2))
        )

        self.client.force_authenticate(user=self.admin)
        ventana = self.client.get('/api/tickets/resumen/')
        todo = self.client.get('/api/tickets/resumen/', {'todo': '1'})

        self.assertEqual(ventana.data['total'], 1)
        self.assertEqual(todo.data['total'], 2)

    def test_resumen_tiempo_respuesta_usa_la_primera_respuesta_de_empresa(self):
        ticket = crear_ticket_servicio(
            creador=self.admin,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad,
            descripcion="Con dos respuestas",
            fecha_observacion=date(2026, 10, 1),
        )
        Ticket.objects.filter(pk=ticket.pk).update(
            fecha_creacion=timezone.make_aware(datetime(2026, 10, 1, 10, 0)),
            estado=EstadoTicket.SUBSANADO_CONFORME,
            fecha_subsanado=timezone.make_aware(datetime(2026, 11, 20, 10, 0)),
        )
        for dia in (4, 8):
            actuacion = TicketActuacion.objects.create(
                ticket=ticket,
                usuario=self.usuario_sup,
                tipo=TipoActuacion.RESPUESTA_EMPRESA,
                ciclo=1,
                contenido=f"Respuesta {dia}",
                estado_anterior=EstadoTicket.ABIERTO,
                estado_nuevo=EstadoTicket.RESPONDIDO,
            )
            TicketActuacion.objects.filter(pk=actuacion.pk).update(
                created_at=timezone.make_aware(datetime(2026, 10, dia, 10, 0))
            )

        self.client.force_authenticate(user=self.admin)
        response = self.client.get(
            '/api/tickets/resumen/', {'empresa': self.empresa.rut, 'todo': '1'}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['respondidos'], 1)
        self.assertEqual(
            response.data['tiempo_respuesta'], {'promedio_dias': 3.0, 'muestra': 1}
        )

    def test_listado_filtra_vencidos_y_abiertos(self):
        vencido = crear_ticket_servicio(
            creador=self.admin,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad,
            descripcion="Vencido con respuesta",
            fecha_observacion=date(2026, 10, 5),
        )
        cerrado = crear_ticket_servicio(
            creador=self.admin,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad,
            descripcion="Vencido y cerrado",
            fecha_observacion=date(2026, 10, 5),
        )
        Ticket.objects.filter(pk=vencido.pk).update(
            estado=EstadoTicket.RESPONDIDO,
            fecha_vencimiento=hoy_en_chile() - timedelta(days=1),
        )
        Ticket.objects.filter(pk=cerrado.pk).update(
            estado=EstadoTicket.CERRADO,
            fecha_vencimiento=hoy_en_chile() - timedelta(days=1),
        )

        self.client.force_authenticate(user=self.admin)
        vencidos = self.client.get(
            '/api/tickets/', {'vencidos': '1', 'page_size': 100}
        )
        codigos_vencidos = {t['codigo'] for t in vencidos.data['results']}
        self.assertIn(vencido.codigo, codigos_vencidos)
        self.assertNotIn(cerrado.codigo, codigos_vencidos)

        abiertos = self.client.get(
            '/api/tickets/', {'abiertos': '1', 'page_size': 100}
        )
        codigos_abiertos = {t['codigo'] for t in abiertos.data['results']}
        self.assertIn(vencido.codigo, codigos_abiertos)
        self.assertNotIn(cerrado.codigo, codigos_abiertos)

    def test_listado_filtra_por_fecha_de_creacion(self):
        antiguo = crear_ticket_servicio(
            creador=self.admin,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad,
            descripcion="Registrado en 2025",
            fecha_observacion=date(2025, 1, 2),
        )
        Ticket.objects.filter(pk=antiguo.pk).update(
            fecha_creacion=timezone.make_aware(datetime(2025, 1, 2))
        )

        self.client.force_authenticate(user=self.admin)
        response = self.client.get('/api/tickets/', {'fecha_desde': '2026-10-01'})
        codigos = {t['codigo'] for t in response.data['results']}

        self.assertIn(self.ticket.codigo, codigos)
        self.assertNotIn(antiguo.codigo, codigos)

    def test_resumen_supervisor_solo_incluye_actividad_de_su_empresa(self):
        otra_empresa = Empresa.objects.create(
            rut="77.777.777-7",
            nombre="Otra Constructora SpA",
            email_contacto="contacto@otra.cl",
        )
        otro_contrato = Contrato.objects.create(
            codigo="CT-2024-099",
            nombre="Otra obra",
            empresa=otra_empresa,
            fecha_inicio=date(2026, 1, 1),
            fecha_termino=date(2026, 12, 31),
            dias_respuesta_ticket=5,
        )
        usuario_otro = Usuario.objects.create_user(email='otro-supervisor@test.cl', nombre='Otro', rol=RolUsuario.SUPERVISOR_EMPRESA)
        supervisor_otro = Supervisor.objects.create(usuario=usuario_otro, empresa=otra_empresa)
        crear_ticket_servicio(
            creador=self.admin,
            empresa=otra_empresa,
            area=self.area,
            supervisor=supervisor_otro,
            prioridad=self.prioridad,
            contrato=otro_contrato,
            descripcion="Observación de otra empresa",
            fecha_observacion=date(2026, 10, 6),
            direccion="Calle Otra 456",
            sector="Centro",
        )

        self.client.force_authenticate(user=self.usuario_sup)
        response = self.client.get('/api/tickets/resumen/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        codigos = [
            actuacion['ticket']['codigo']
            for actuacion in response.data['actividad_reciente']
        ]
        self.assertTrue(codigos)
        self.assertEqual(set(codigos), {self.ticket.codigo})

    def test_reporte_tickets_pdf(self):
        self.client.force_authenticate(user=self.admin)
        response = self.client.get('/api/reportes/tickets.pdf')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(len(response.content) > 1000)

    def test_reporte_tickets_aplica_filtros_del_dashboard(self):
        otra_area = Area.objects.create(nombre="Tránsito")
        otro_supervisor_usuario = Usuario.objects.create_user(
            email="sup2@losandes.cl",
            password="pass",
            nombre="Carlos Herrera",
            rut="8.765.432-1",
            rol=RolUsuario.SUPERVISOR_EMPRESA,
        )
        otro_supervisor = Supervisor.objects.create(
            usuario=otro_supervisor_usuario,
            empresa=self.empresa,
            area=otra_area,
        )
        otra_empresa = Empresa.objects.create(
            rut="77.777.777-7",
            nombre="Otra Constructora SpA",
        )
        otro_supervisor_empresa = Usuario.objects.create_user(
            email="sup3@otra.cl",
            password="pass",
            nombre="Andrea Rojas",
            rut="7.654.321-0",
            rol=RolUsuario.SUPERVISOR_EMPRESA,
        )
        supervisor_otra_empresa = Supervisor.objects.create(
            usuario=otro_supervisor_empresa,
            empresa=otra_empresa,
            area=self.area,
        )

        ticket_vencido = crear_ticket_servicio(
            creador=self.admin,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad,
            descripcion="Mismo contexto, estado distinto",
            fecha_observacion=date(2026, 10, 6),
        )
        ticket_otra_area = crear_ticket_servicio(
            creador=self.admin,
            empresa=self.empresa,
            area=otra_area,
            supervisor=self.supervisor,
            prioridad=self.prioridad,
            descripcion="Otra área",
            fecha_observacion=date(2026, 10, 6),
        )
        ticket_otro_supervisor = crear_ticket_servicio(
            creador=self.admin,
            empresa=self.empresa,
            area=self.area,
            supervisor=otro_supervisor,
            prioridad=self.prioridad,
            descripcion="Otro supervisor",
            fecha_observacion=date(2026, 10, 6),
        )
        ticket_otra_empresa = crear_ticket_servicio(
            creador=self.admin,
            empresa=otra_empresa,
            area=self.area,
            supervisor=supervisor_otra_empresa,
            prioridad=self.prioridad,
            descripcion="Otra empresa",
            fecha_observacion=date(2026, 10, 6),
        )
        ticket_fuera = crear_ticket_servicio(
            creador=self.admin,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad,
            descripcion="Fuera del rango de fechas",
            fecha_observacion=date(2025, 12, 1),
        )
        Ticket.objects.filter(pk=ticket_vencido.pk).update(
            estado=EstadoTicket.VENCIDO,
            fecha_creacion=timezone.make_aware(datetime(2026, 10, 6)),
        )
        for ticket, creado in (
            (self.ticket, datetime(2026, 10, 5)),
            (ticket_otra_area, datetime(2026, 10, 6)),
            (ticket_otro_supervisor, datetime(2026, 10, 6)),
            (ticket_otra_empresa, datetime(2026, 10, 6)),
            (ticket_fuera, datetime(2025, 12, 1)),
        ):
            Ticket.objects.filter(pk=ticket.pk).update(
                fecha_creacion=timezone.make_aware(creado)
            )

        self._respuestas_para_filtro()
        self.client.force_authenticate(user=self.admin)
        response = self.client.get(
            '/api/tickets/reporte/',
            {
                'empresa': self.empresa.rut,
                'area': self.area.nombre,
                'estado': 'RESPONDIDO',
                'supervisor': self.usuario_sup.rut,
                'fecha_desde': '2026-10-01',
                'fecha_hasta': '2026-10-31',
            },
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            [ticket['codigo'] for ticket in response.data['results']],
            [self.ticket.codigo],
        )

    def test_parametros_invalidos_devuelven_400(self):
        self.client.force_authenticate(user=self.admin)
        for ruta, parametros in (
            ('/api/tickets/', {'fecha_desde': 'abc'}),
            ('/api/tickets/', {'fecha_hasta': '2026-99-99'}),
            ('/api/tickets/', {'vencimiento_desde': 'x'}),
            ('/api/tickets/', {'cierre_hasta': 'x'}),
            ('/api/dashboard/', {'fecha_desde': 'abc'}),
            ('/api/tickets/resumen/', {'fecha_hasta': 'abc'}),
            ('/api/tickets/reporte/', {'fecha_desde': 'abc'}),
            ('/api/reportes/tickets.pdf', {'fecha_hasta': 'abc'}),
        ):
            with self.subTest(ruta=ruta, parametros=parametros):
                respuesta = self.client.get(ruta, parametros)
                self.assertEqual(respuesta.status_code, 400)

        texto_invalido = self.client.post(
            f'/api/tickets/{self.ticket.codigo}/actuaciones/',
            {'tipo': 'COMENTARIO', 'texto': ['x']},
            format='json',
        )
        self.assertEqual(texto_invalido.status_code, 400)
        tipo_invalido = self.client.post(
            f'/api/tickets/{self.ticket.codigo}/actuaciones/',
            {'tipo': ['COMENTARIO'], 'texto': 'x'},
            format='json',
        )
        self.assertEqual(tipo_invalido.status_code, 400)
        conformidad_invalida = self.client.post(
            f'/api/tickets/{self.ticket.codigo}/conformidad/',
            {'texto': ['x']},
            format='json',
        )
        self.assertEqual(conformidad_invalida.status_code, 400)

        Notificacion.objects.bulk_create([
            Notificacion(
                usuario=self.admin, ticket=self.ticket,
                tipo=TipoActuacion.COMENTARIO, texto=f'Aviso {indice}',
            )
            for indice in range(205)
        ])
        notificaciones = self.client.get('/api/notificaciones/?page_size=100000')
        self.assertEqual(notificaciones.status_code, 200)
        self.assertEqual(len(notificaciones.data['results']), 200)

    def test_subidas_rechazan_tamano_cantidad_y_firma(self):
        self.client.force_authenticate(user=self.admin)
        ruta = f'/api/tickets/{self.ticket.codigo}/actuaciones/'
        foto = b'\xff\xd8\xff\xe0imagen'

        demasiadas = self.client.post(
            ruta,
            {
                'tipo': 'COMENTARIO', 'texto': 'fotos',
                'fotos': [
                    SimpleUploadedFile(f'foto{indice}.jpg', foto, content_type='image/jpeg')
                    for indice in range(6)
                ],
            },
            format='multipart',
        )
        self.assertEqual(demasiadas.status_code, 400)

        gigante = self.client.post(
            ruta,
            {
                'tipo': 'COMENTARIO', 'texto': 'grande',
                'fotos': [SimpleUploadedFile(
                    'grande.jpg', foto + b'\x00' * (10 * 1024 * 1024),
                    content_type='image/jpeg',
                )],
            },
            format='multipart',
        )
        self.assertEqual(gigante.status_code, 400)

        firma_falsa = self.client.post(
            ruta,
            {
                'tipo': 'COMENTARIO', 'texto': 'falsa',
                'fotos': [SimpleUploadedFile('falsa.jpg', b'no imagen', content_type='image/jpeg')],
            },
            format='multipart',
        )
        self.assertEqual(firma_falsa.status_code, 400)

        extension_invalida = self.client.post(
            ruta,
            {
                'tipo': 'COMENTARIO', 'texto': 'exe',
                'adjuntos': [SimpleUploadedFile('script.exe', b'MZ', content_type='application/octet-stream')],
            },
            format='multipart',
        )
        self.assertEqual(extension_invalida.status_code, 400)

        pdf_falso = self.client.post(
            ruta,
            {
                'tipo': 'COMENTARIO', 'texto': 'pdf',
                'adjuntos': [SimpleUploadedFile('falso.pdf', b'no pdf', content_type='application/pdf')],
            },
            format='multipart',
        )
        self.assertEqual(pdf_falso.status_code, 400)

        valida = self.client.post(
            ruta,
            {
                'tipo': 'COMENTARIO', 'texto': 'adjunto',
                'adjuntos': [SimpleUploadedFile('real.pdf', b'%PDF-1.4\ncontenido', content_type='application/pdf')],
            },
            format='multipart',
        )
        self.assertEqual(valida.status_code, 201)

    def test_dashboard_filtros_aplican_a_proximos_y_actividad(self):
        antiguo = crear_ticket_servicio(
            creador=self.admin,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad,
            descripcion="Ticket antiguo fuera del filtro",
            fecha_observacion=date(2025, 1, 2),
        )
        for ticket, creado in (
            (self.ticket, datetime(2026, 10, 5)),
            (antiguo, datetime(2025, 1, 2)),
        ):
            Ticket.objects.filter(pk=ticket.pk).update(
                fecha_creacion=timezone.make_aware(creado),
            )
        self.client.force_authenticate(user=self.admin)
        respuesta = self.client.get('/api/dashboard/', {
            'fecha_desde': '2026-10-01',
            'fecha_hasta': '2026-10-31',
        })
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual({t['codigo'] for t in respuesta.data['proximos_vencer']}, {self.ticket.codigo})
        self.assertEqual(
            {a['ticket']['codigo'] for a in respuesta.data['actividad_reciente']},
            {self.ticket.codigo},
        )

    def test_reporte_pdf_respeta_fecha_hasta(self):
        from unittest.mock import patch

        antiguo = crear_ticket_servicio(
            creador=self.admin,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad,
            descripcion="Ticket de octubre",
            fecha_observacion=date(2026, 10, 5),
        )
        futuro = crear_ticket_servicio(
            creador=self.admin,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad,
            descripcion="Ticket de noviembre",
            fecha_observacion=date(2026, 11, 5),
        )
        Ticket.objects.filter(pk=antiguo.pk).update(
            fecha_creacion=timezone.make_aware(datetime(2026, 10, 5)),
        )
        Ticket.objects.filter(pk=futuro.pk).update(
            fecha_creacion=timezone.make_aware(datetime(2026, 11, 5)),
        )
        self.client.force_authenticate(user=self.admin)
        with patch('tickets.dashboard_views.generar_pdf_listado_tickets', return_value=b'%PDF') as pdf:
            respuesta = self.client.get('/api/reportes/tickets.pdf', {'fecha_hasta': '2026-10-31'})
        self.assertEqual(respuesta.status_code, 200)
        codigos = set(pdf.call_args.kwargs['tickets_qs'].values_list('codigo', flat=True))
        self.assertIn(antiguo.codigo, codigos)
        self.assertNotIn(futuro.codigo, codigos)
        self.assertIn('Hasta: 2026-10-31', pdf.call_args.kwargs['filtros_texto'])

    def test_pdfs_escapan_texto_dinamico(self):
        self.ticket.descripcion = '<b>hola <img src=x>'
        self.ticket.save(update_fields=['descripcion'])
        TicketActuacion.objects.create(
            ticket=self.ticket, usuario=self.admin, tipo=TipoActuacion.COMENTARIO,
            ciclo=1, contenido='<b>comentario <img src=x>',
            estado_anterior=EstadoTicket.ABIERTO, estado_nuevo=EstadoTicket.ABIERTO,
        )
        self.client.force_authenticate(user=self.admin)
        ficha = self.client.get(f'/api/tickets/{self.ticket.codigo}/timeline.pdf')
        listado = self.client.get('/api/reportes/tickets.pdf')
        self.assertEqual(ficha.status_code, 200)
        self.assertEqual(listado.status_code, 200)
        self.assertTrue(ficha.content.startswith(b'%PDF'))
        self.assertTrue(listado.content.startswith(b'%PDF'))

    def test_listado_y_reporte_no_agregan_consultas_por_ticket(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.client.force_authenticate(user=self.admin)
        with CaptureQueriesContext(connection) as inicial_listado:
            self.assertEqual(self.client.get('/api/tickets/?page_size=50').status_code, 200)
        with CaptureQueriesContext(connection) as inicial_reporte:
            self.assertEqual(
                self.client.get('/api/tickets/reporte/?page_size=50').status_code,
                200,
            )
        for indice in range(5):
            crear_ticket_servicio(
                creador=self.admin,
                empresa=self.empresa,
                area=self.area,
                supervisor=self.supervisor,
                prioridad=self.prioridad,
                descripcion=f"Ticket extra {indice}",
                fecha_observacion=date(2026, 10, 5),
            )
        with CaptureQueriesContext(connection) as final_listado:
            self.assertEqual(self.client.get('/api/tickets/?page_size=50').status_code, 200)
        with CaptureQueriesContext(connection) as final_reporte:
            self.assertEqual(
                self.client.get('/api/tickets/reporte/?page_size=50').status_code,
                200,
            )
        self.assertLessEqual(
            len(final_listado.captured_queries),
            len(inicial_listado.captured_queries) + 1,
        )
        self.assertLessEqual(
            len(final_reporte.captured_queries),
            len(inicial_reporte.captured_queries) + 1,
        )

    def test_empresa_con_tickets_no_se_puede_eliminar(self):
        self.client.force_authenticate(user=self.admin)
        respuesta = self.client.delete(
            f'/api/configuracion/admin/empresas/{self.empresa.rut}/'
        )
        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('detail', respuesta.data)

    def test_timeline_ticket_pdf(self):
        self.client.force_authenticate(user=self.admin)
        response = self.client.get(f'/api/tickets/{self.ticket.codigo}/timeline.pdf')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(len(response.content) > 1000)

    def test_catalogos_endpoints(self):
        self.client.force_authenticate(user=self.admin)

        resp_areas = self.client.get('/api/areas/')
        self.assertEqual(resp_areas.status_code, status.HTTP_200_OK)

        resp_prioridades = self.client.get('/api/prioridades/')
        self.assertEqual(resp_prioridades.status_code, status.HTTP_200_OK)

        resp_empresas = self.client.get('/api/empresas/')
        self.assertEqual(resp_empresas.status_code, status.HTTP_200_OK)

        resp_contratos = self.client.get('/api/contratos/')
        self.assertEqual(resp_contratos.status_code, status.HTTP_200_OK)

    def test_enlace_consulta_publica(self):
        # 1. Admin genera token de consulta pública
        self.client.force_authenticate(user=self.admin)
        gen_resp = self.client.post(f'/api/tickets/{self.ticket.codigo}/enlace-consulta/')
        self.assertEqual(gen_resp.status_code, status.HTTP_200_OK)
        token = gen_resp.data.get('token')
        self.assertTrue(token)

        # 2. Usuario anónimo consulta mediante el token público
        self.client.logout()
        pub_resp = self.client.get(f'/api/consulta/{token}/')
        self.assertEqual(pub_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(pub_resp.data['codigo'], self.ticket.codigo)
        self.assertNotIn('contrato_detalle', pub_resp.data)
        self.assertNotIn('puede_editar', pub_resp.data)
        self.assertNotIn('acciones_permitidas', pub_resp.data)
        self.assertIsNone(pub_resp.data['creador']['rut'])
        self.assertEqual(pub_resp.data['supervisores_empresa'], [])
        self.assertEqual(pub_resp.data['contrato'], self.contrato.codigo)
        for actuacion in pub_resp.data['actuaciones']:
            if actuacion['autor']:
                self.assertNotIn('rut', actuacion['autor'])

        # 3. El token queda consumido y no puede reutilizarse
        repetida = self.client.get(f'/api/consulta/{token}/')
        self.assertEqual(repetida.status_code, status.HTTP_404_NOT_FOUND)

    def test_enlace_consulta_expirado(self):
        self.client.force_authenticate(user=self.admin)
        gen_resp = self.client.post(f'/api/tickets/{self.ticket.codigo}/enlace-consulta/')
        token = gen_resp.data['token']
        self.ticket.enlaces_consulta.filter(token=token).update(
            expira_en=timezone.now() - timedelta(days=1)
        )

        self.client.logout()
        response = self.client.get(f'/api/consulta/{token}/')

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_notificaciones_y_marcar_leidas(self):
        # Verificar que el supervisor recibió la notificación de creación del ticket
        self.client.force_authenticate(user=self.usuario_sup)
        resp_notif = self.client.get('/api/notificaciones/?page_size=10')
        self.assertEqual(resp_notif.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(resp_notif.data['count'], 1)
        self.assertGreaterEqual(resp_notif.data['no_leidas'], 1)

        # Marcar como leídas
        marcar_resp = self.client.post('/api/notificaciones/marcar-leidas/', {})
        self.assertEqual(marcar_resp.status_code, status.HTTP_200_OK)

        resp_after = self.client.get('/api/notificaciones/?page_size=10')
        self.assertEqual(resp_after.data['no_leidas'], 0)

    def test_notificaciones_pagina_resultados(self):
        for indice in range(3):
            Notificacion.objects.create(
                usuario=self.admin,
                ticket=self.ticket,
                tipo=TipoActuacion.COMENTARIO,
                texto=f"Notificación {indice}",
            )

        self.client.force_authenticate(user=self.admin)
        primera = self.client.get('/api/notificaciones/?page_size=2&page=1')
        segunda = self.client.get('/api/notificaciones/?page_size=2&page=2')

        self.assertEqual(primera.status_code, status.HTTP_200_OK)
        self.assertEqual(primera.data['count'], 3)
        self.assertEqual(len(primera.data['results']), 2)
        self.assertEqual(primera.data['next'], 2)
        self.assertEqual(len(segunda.data['results']), 1)
        self.assertEqual(segunda.data['previous'], 1)
        self.assertIsNone(segunda.data['next'])
        ids_primera = {item['id'] for item in primera.data['results']}
        ids_segunda = {item['id'] for item in segunda.data['results']}
        self.assertFalse(ids_primera & ids_segunda)

    def test_comando_revisar_vencimientos(self):
        # Crear un ticket vencido
        ticket_vencido = crear_ticket_servicio(
            creador=self.admin,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad,
            descripcion="Ticket pasado de plazo",
            fecha_observacion=date(2026, 9, 1),
        )
        self.assertEqual(ticket_vencido.estado, EstadoTicket.ABIERTO)

        # Un ticket que vence hoy todavía está dentro del plazo.
        ticket_vence_hoy = crear_ticket_servicio(
            creador=self.admin,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad,
            descripcion="Ticket que vence hoy",
            fecha_observacion=date(2026, 9, 1),
        )
        Ticket.objects.filter(pk=ticket_vence_hoy.pk).update(
            fecha_vencimiento=hoy_en_chile()
        )

        # Ejecutar comando
        call_command('revisar_vencimientos')
        ticket_vencido.refresh_from_db()
        ticket_vence_hoy.refresh_from_db()
        self.assertEqual(ticket_vencido.estado, EstadoTicket.VENCIDO)
        self.assertEqual(ticket_vence_hoy.estado, EstadoTicket.ABIERTO)

    def test_comando_emitir_recordatorios(self):
        # Ejecutar comando de recordatorios
        call_command('emitir_recordatorios')
        # Verificar que se generó actuación de recordatorio en ticket
        tiene_recordatorio = self.ticket.actuaciones.filter(tipo=TipoActuacion.RECORDATORIO).exists()
        # Si vence a futuro o próximo, o no duplicado
        self.assertIsNotNone(tiene_recordatorio)

    def test_crear_ticket_autoselecciona_contrato_vigente_y_supervisor(self):
        self.client.force_authenticate(user=self.admin)
        # Se envía solo la empresa, el backend debe enlazar el contrato vigente y su supervisor
        payload = {
            "empresa_rut": self.empresa.rut,
            "area": "Obras Municipales",
            "prioridad": "NORMAL",
            "fecha_observacion": "2026-10-06",
            "descripcion": "Observación con asignación automática de contrato y supervisor",
            "direccion": "Av. Principal 456",
        }
        response = self.client.post('/api/tickets/', payload)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['contrato'], self.contrato.codigo)
        self.assertEqual(response.data['supervisores_empresa'][0]['nombre'], self.supervisor.usuario.nombre)

    def test_crear_ticket_falla_si_empresa_no_tiene_contrato_vigente(self):
        self.client.force_authenticate(user=self.admin)
        otra_empresa = Empresa.objects.create(
            rut="77.888.999-0",
            nombre="Constructora Sin Contrato SpA",
            email_contacto="sincontrato@test.cl",
        )
        payload = {
            "empresa_rut": otra_empresa.rut,
            "area": "Obras Municipales",
            "prioridad": "NORMAL",
            "fecha_observacion": "2026-10-06",
            "descripcion": "Intento de ticket sin contrato",
            "direccion": "Av. Principal 456",
        }
        response = self.client.post('/api/tickets/', payload)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("contrato", response.data)

    def test_supervisor_solo_ve_sus_tickets_asociados(self):
        # Crear otra empresa, contrato y supervisor distinto con su propio ticket
        otra_empresa = Empresa.objects.create(
            rut="88.777.666-5",
            nombre="Empresa Otra SpA",
            email_contacto="otra@test.cl",
        )
        usuario_sup2 = Usuario.objects.create_user(
            email="sup2@otra.cl",
            password="pass",
            nombre="Segundo Supervisor",
            rut="12.345.678-9",
            rol=RolUsuario.SUPERVISOR_EMPRESA,
        )
        sup2 = Supervisor.objects.create(
            usuario=usuario_sup2,
            empresa=otra_empresa,
            area=self.area,
        )
        contrato2 = Contrato.objects.create(
            codigo="CT-2026-099",
            nombre="Contrato de Limpieza",
            empresa=otra_empresa,
            fecha_inicio=date(2026, 1, 1),
            fecha_termino=date(2026, 12, 31),
        )
        ticket_otro = crear_ticket_servicio(
            creador=self.admin,
            empresa=otra_empresa,
            area=self.area,
            supervisor=sup2,
            prioridad=self.prioridad,
            contrato=contrato2,
            descripcion="Ticket de otra empresa/supervisor",
            fecha_observacion=date(2026, 10, 6),
        )

        # 1. El primer supervisor sólo debe ver self.ticket, no ticket_otro
        self.client.force_authenticate(user=self.usuario_sup)
        resp_lista = self.client.get('/api/tickets/')
        self.assertEqual(resp_lista.status_code, status.HTTP_200_OK)
        codigos = [t['codigo'] for t in resp_lista.data['results']]
        self.assertIn(self.ticket.codigo, codigos)
        self.assertNotIn(ticket_otro.codigo, codigos)

        # 2. El primer supervisor no puede ver detalle del ticket_otro
        resp_detalle = self.client.get(f'/api/tickets/{ticket_otro.codigo}/')
        self.assertEqual(resp_detalle.status_code, status.HTTP_404_NOT_FOUND)

        # 3. El primer supervisor no puede ingresar actuaciones en ticket_otro
        resp_act = self.client.post(
            f'/api/tickets/{ticket_otro.codigo}/actuaciones/',
            {'tipo': 'RESPUESTA', 'texto': 'Intento no autorizado'},
        )
        self.assertEqual(resp_act.status_code, status.HTTP_404_NOT_FOUND)


class EdicionTicketAPITestCase(ArchivosTemporalesMixin, TestCase):
    def setUp(self):
        self.client = APIClient()
        self.area = Area.objects.create(nombre="Obras Municipales")
        self.area2 = Area.objects.create(nombre="Medio Ambiente")
        self.prioridad = Prioridad.objects.create(nombre="Normal", dias_habiles=5, orden=4)
        self.urgente = Prioridad.objects.create(nombre="Urgente", dias_habiles=1, orden=1)
        self.admin = Usuario.objects.create_user(
            email="admin-edicion@test.cl", password="pass", nombre="Admin",
            rol=RolUsuario.ADMINISTRADOR,
        )
        self.director = Usuario.objects.create_user(
            email="director-edicion@test.cl", password="pass", nombre="Directora",
            rol=RolUsuario.DIRECTOR, area=self.area,
        )
        self.inspector = Usuario.objects.create_user(
            email="inspector-edicion@test.cl", password="pass", nombre="Inspectora",
            rol=RolUsuario.USUARIO_MUNICIPAL, area=self.area,
        )
        self.otro_inspector = Usuario.objects.create_user(
            email="otro-edicion@test.cl", password="pass", nombre="Otro inspector",
            rol=RolUsuario.USUARIO_MUNICIPAL, area=self.area,
        )
        self.inspector_area2 = Usuario.objects.create_user(
            email="inspector-ambiente@test.cl", password="pass", nombre="Inspectora Ambiente",
            rol=RolUsuario.USUARIO_MUNICIPAL, area=self.area2,
        )
        self.inspector_area2.areas.add(self.area2)
        self.empresa = Empresa.objects.create(rut="76123456-7", nombre="Constructora Uno")
        self.contrato = Contrato.objects.create(
            codigo="CT-2026-001", nombre="Contrato uno", empresa=self.empresa,
            fecha_inicio=date(2026, 1, 1), fecha_termino=date(2026, 12, 31),
        )
        self.usuario_sup = Usuario.objects.create_user(
            email="sup-edicion@test.cl", password="pass", nombre="Supervisor Uno",
            rol=RolUsuario.SUPERVISOR_EMPRESA,
        )
        self.supervisor = Supervisor.objects.create(
            usuario=self.usuario_sup, empresa=self.empresa,
        )
        self.empresa2 = Empresa.objects.create(rut="76987654-3", nombre="Constructora Dos")
        self.contrato2 = Contrato.objects.create(
            codigo="CT-2026-002", nombre="Contrato dos", empresa=self.empresa2,
            fecha_inicio=date(2026, 1, 1), fecha_termino=date(2026, 12, 31),
        )
        self.usuario_sup2 = Usuario.objects.create_user(
            email="sup-dos-edicion@test.cl", password="pass", nombre="Supervisor Dos",
            rol=RolUsuario.SUPERVISOR_EMPRESA,
        )
        self.supervisor2 = Supervisor.objects.create(
            usuario=self.usuario_sup2, empresa=self.empresa2,
        )
        self.ticket = crear_ticket_servicio(
            creador=self.inspector,
            empresa=self.empresa,
            area=self.area,
            supervisor=self.supervisor,
            prioridad=self.prioridad,
            contrato=self.contrato,
            descripcion="Observación original",
            fecha_observacion=date(2026, 10, 5),
            direccion="Calle Prat 123",
            sector="Centro",
        )

    def _payload(self, **cambios):
        datos = {
            "empresa_rut": self.empresa.rut,
            "contrato": self.contrato.codigo,
            "area": self.area.nombre,
            "prioridad": self.prioridad.nombre,
            "fecha_observacion": "2026-10-05",
            "descripcion": "Observación original",
            "direccion": "Calle Prat 123",
            "sector": "Centro",
            "referencia": "",
            "latitud": None,
            "longitud": None,
        }
        datos.update(cambios)
        return datos

    def test_admin_cambia_area_y_responsable_juntos(self):
        self.client.force_authenticate(user=self.admin)
        with self.captureOnCommitCallbacks(execute=True):
            respuesta = self.client.patch(
                f'/api/tickets/{self.ticket.codigo}/',
                self._payload(
                    area=self.area2.nombre,
                    responsable_id=self.inspector_area2.id,
                ),
                format='json',
            )
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK, respuesta.data)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.area, self.area2)
        self.assertEqual(self.ticket.responsable, self.inspector_area2)
        self.assertTrue(
            self.ticket.actuaciones.filter(
                tipo=TipoActuacion.EDICION,
                contenido__contains='Responsable municipal',
            ).exists()
        )
        self.assertTrue(
            Notificacion.objects.filter(
                usuario=self.inspector_area2, ticket=self.ticket,
                texto__icontains="editado",
            ).exists()
        )
        self.assertEqual(
            set(mail.outbox[-1].bcc),
            {self.usuario_sup.email, self.inspector_area2.email},
        )

        self.client.force_authenticate(user=self.inspector_area2)
        detalle = self.client.get(f'/api/tickets/{self.ticket.codigo}/').data
        self.assertTrue(detalle['puede_participar'])
        self.assertFalse(detalle['puede_editar'])
        self.assertEqual(
            self.client.post(
                f'/api/tickets/{self.ticket.codigo}/actuaciones/',
                {'tipo': 'COMENTARIO', 'texto': 'Revisión inicial'},
            ).status_code,
            status.HTTP_201_CREATED,
        )

    def test_director_cambia_area_y_responsable(self):
        self.client.force_authenticate(user=self.director)
        respuesta = self.client.patch(
            f'/api/tickets/{self.ticket.codigo}/',
            self._payload(
                area=self.area2.nombre,
                responsable_id=self.inspector_area2.id,
            ),
            format='json',
        )
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK, respuesta.data)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.area, self.area2)
        self.assertEqual(self.ticket.responsable, self.inspector_area2)

    def test_cambio_de_area_sin_responsable_se_rechaza(self):
        self.client.force_authenticate(user=self.director)
        respuesta = self.client.patch(
            f'/api/tickets/{self.ticket.codigo}/',
            self._payload(area=self.area2.nombre),
            format='json',
        )
        self.assertEqual(respuesta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('responsable_id', respuesta.data)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.area, self.area)

    def test_no_permite_cambiar_responsable_sin_cambiar_area(self):
        self.client.force_authenticate(user=self.admin)
        respuesta = self.client.patch(
            f'/api/tickets/{self.ticket.codigo}/',
            self._payload(responsable_id=self.otro_inspector.id),
            format='json',
        )
        self.assertEqual(respuesta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('responsable_id', respuesta.data)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.responsable, self.inspector)

    def test_rechaza_responsable_que_no_es_inspector_del_area_destino(self):
        self.client.force_authenticate(user=self.admin)
        respuesta = self.client.patch(
            f'/api/tickets/{self.ticket.codigo}/',
            self._payload(
                area=self.area2.nombre,
                responsable_id=self.otro_inspector.id,
            ),
            format='json',
        )
        self.assertEqual(respuesta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('responsable_id', respuesta.data)

        respuesta = self.client.patch(
            f'/api/tickets/{self.ticket.codigo}/',
            self._payload(
                area=self.area2.nombre,
                responsable_id=self.admin.id,
            ),
            format='json',
        )
        self.assertEqual(respuesta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('responsable_id', respuesta.data)

    def test_creador_edita_empresa_prioridad_y_notifica_a_ambos_equipos(self):
        self.client.force_authenticate(user=self.inspector)

        with self.captureOnCommitCallbacks(execute=True):
            respuesta = self.client.patch(
                f'/api/tickets/{self.ticket.codigo}/',
                self._payload(
                    empresa_rut=self.empresa2.rut,
                    contrato=self.contrato2.codigo,
                    prioridad=self.urgente.nombre,
                    descripcion="Observación corregida",
                ),
                format='json',
            )

        self.assertEqual(respuesta.status_code, status.HTTP_200_OK, respuesta.data)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.empresa, self.empresa2)
        self.assertEqual(self.ticket.contrato, self.contrato2)
        self.assertEqual(self.ticket.prioridad, self.urgente)
        self.assertEqual(self.ticket.plazo_dias_habiles, 1)
        self.assertEqual(self.ticket.fecha_vencimiento, date(2026, 10, 6))
        self.assertIsNone(self.ticket.supervisor)
        self.assertTrue(
            self.ticket.actuaciones.filter(tipo=TipoActuacion.EDICION).exists()
        )
        self.assertTrue(
            Notificacion.objects.filter(
                usuario=self.usuario_sup, ticket__isnull=True,
                contrato=self.contrato, texto__icontains="reasignado",
            ).exists()
        )
        self.assertTrue(
            Notificacion.objects.filter(
                usuario=self.usuario_sup2, ticket=self.ticket,
                texto__icontains="reasignado",
            ).exists()
        )
        self.assertEqual(
            [set(correo.bcc) for correo in mail.outbox[-2:]],
            [{self.usuario_sup.email}, {self.usuario_sup2.email}],
        )
        correo_nuevo = next(
            correo for correo in mail.outbox if self.usuario_sup2.email in correo.bcc
        )
        self.assertEqual(
            correo_nuevo.subject,
            f"[{self.ticket.codigo}] Ticket reasignado a su empresa - Municipalidad de Nacimiento",
        )
        for antecedente in (
            "Constructora Dos (76.987.654-3)",
            "Contrato: CT-2026-002 - Contrato dos",
            "Área: Obras Municipales",
            "Estado actual: Abierto",
            "Prioridad: Urgente",
            "Plazo: 1 día hábil",
            "Fecha de vencimiento: 06-10-2026",
            "Descripción: Observación corregida",
            "Cambios registrados:",
        ):
            self.assertIn(antecedente, correo_nuevo.body)
        self.client.force_authenticate(user=self.usuario_sup)
        avisos_antiguos = self.client.get('/api/notificaciones/').data['results']
        self.assertTrue(any(
            aviso['ticket'] is None and 'reasignado' in aviso['texto']
            for aviso in avisos_antiguos
        ))

    def test_guardar_sin_cambios_no_audita_ni_notifica(self):
        self.client.force_authenticate(user=self.inspector)

        respuesta = self.client.patch(
            f'/api/tickets/{self.ticket.codigo}/',
            self._payload(),
            format='json',
        )

        self.assertEqual(respuesta.status_code, status.HTTP_200_OK, respuesta.data)
        self.assertFalse(
            self.ticket.actuaciones.filter(tipo=TipoActuacion.EDICION).exists()
        )
        self.assertFalse(
            Notificacion.objects.filter(tipo=TipoActuacion.EDICION).exists()
        )

    def test_solo_el_creador_puede_editar_dentro_del_plazo(self):
        self.client.force_authenticate(user=self.otro_inspector)

        respuesta = self.client.patch(
            f'/api/tickets/{self.ticket.codigo}/',
            self._payload(descripcion="Intento ajeno"),
            format='json',
        )

        self.assertEqual(respuesta.status_code, status.HTTP_403_FORBIDDEN)

    def test_plazo_vencido_bloquea_al_creador_pero_no_al_admin(self):
        Ticket.objects.filter(pk=self.ticket.pk).update(
            fecha_creacion=timezone.now() - timedelta(minutes=31)
        )
        self.client.force_authenticate(user=self.inspector)

        vencido = self.client.patch(
            f'/api/tickets/{self.ticket.codigo}/',
            self._payload(descripcion="Fuera de plazo"),
            format='json',
        )
        self.assertEqual(vencido.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.admin)
        permitido = self.client.patch(
            f'/api/tickets/{self.ticket.codigo}/',
            self._payload(descripcion="Ajuste administrativo"),
            format='json',
        )
        self.assertEqual(permitido.status_code, status.HTTP_200_OK, permitido.data)

    def test_ticket_subsanado_o_cerrado_solo_lo_edita_el_admin(self):
        for estado in (EstadoTicket.SUBSANADO_CONFORME, EstadoTicket.CERRADO):
            Ticket.objects.filter(pk=self.ticket.pk).update(estado=estado)
            for usuario in (self.inspector, self.director):
                self.client.force_authenticate(user=usuario)
                respuesta = self.client.patch(
                    f'/api/tickets/{self.ticket.codigo}/',
                    self._payload(descripcion="Edición tras el cierre"),
                    format='json',
                )
                self.assertEqual(
                    respuesta.status_code, status.HTTP_403_FORBIDDEN,
                    (estado, usuario.nombre),
                )
                detalle = self.client.get(f'/api/tickets/{self.ticket.codigo}/').data
                self.assertFalse(detalle['puede_editar'], (estado, usuario.nombre))

            self.client.force_authenticate(user=self.admin)
            permitido = self.client.patch(
                f'/api/tickets/{self.ticket.codigo}/',
                self._payload(descripcion=f"Ajuste administrativo {estado}"),
                format='json',
            )
            self.assertEqual(permitido.status_code, status.HTTP_200_OK, (estado, permitido.data))
            self.assertTrue(permitido.data['puede_editar'])

    def test_director_edita_sin_limite_de_tiempo(self):
        Ticket.objects.filter(pk=self.ticket.pk).update(
            fecha_creacion=timezone.now() - timedelta(minutes=31)
        )
        self.client.force_authenticate(user=self.director)

        respuesta = self.client.patch(
            f'/api/tickets/{self.ticket.codigo}/',
            self._payload(descripcion="Corrección de dirección"),
            format='json',
        )

        self.assertEqual(respuesta.status_code, status.HTTP_200_OK, respuesta.data)

    def test_editar_ticket_conserva_la_postergacion_del_plazo(self):
        self.client.force_authenticate(user=self.usuario_sup)
        self.assertEqual(
            self.client.post(
                f'/api/tickets/{self.ticket.codigo}/actuaciones/',
                {'tipo': 'RESPUESTA', 'texto': 'Respuesta inicial'},
            ).status_code,
            201,
        )
        self.ticket.refresh_from_db()
        vencimiento_original = self.ticket.fecha_vencimiento
        self.client.force_authenticate(user=self.admin)
        self.assertEqual(
            self.client.post(
                f'/api/tickets/{self.ticket.codigo}/actuaciones/',
                {
                    'tipo': 'SOLICITUD_SUBSANACION',
                    'texto': 'Falta corregir',
                    'dias_postergacion': 2,
                },
            ).status_code,
            201,
        )
        self.ticket.refresh_from_db()
        vencimiento_extendido = self.ticket.fecha_vencimiento
        self.assertEqual(self.ticket.fecha_vencimiento_original, vencimiento_original)
        self.assertNotEqual(vencimiento_extendido, vencimiento_original)

        respuesta = self.client.patch(
            f'/api/tickets/{self.ticket.codigo}/',
            self._payload(descripcion="Descripción corregida"),
            format='json',
        )
        self.assertEqual(respuesta.status_code, status.HTTP_200_OK, respuesta.data)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.fecha_vencimiento, vencimiento_extendido)
        self.assertEqual(self.ticket.fecha_vencimiento_original, vencimiento_original)
        ultima = self.ticket.actuaciones.filter(tipo=TipoActuacion.EDICION).order_by('-id').first()
        self.assertNotIn('Fecha de vencimiento', ultima.contenido)

    def test_creador_no_puede_cambiar_fecha_sin_autorizacion(self):
        self.client.force_authenticate(user=self.inspector)

        respuesta = self.client.patch(
            f'/api/tickets/{self.ticket.codigo}/',
            self._payload(fecha_observacion="2026-10-06"),
            format='json',
        )

        self.assertEqual(respuesta.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('fecha_observacion', respuesta.data)

    def test_cambio_a_empresa_sin_supervisores_o_contrato_se_rechaza(self):
        empresa_sin_equipo = Empresa.objects.create(
            rut="76555555-5", nombre="Constructora Sin Equipo"
        )
        Contrato.objects.create(
            codigo="CT-2026-003", nombre="Contrato sin equipo",
            empresa=empresa_sin_equipo, fecha_inicio=date(2026, 1, 1),
            fecha_termino=date(2026, 12, 31),
        )
        self.client.force_authenticate(user=self.admin)

        respuesta = self.client.patch(
            f'/api/tickets/{self.ticket.codigo}/',
            self._payload(
                empresa_rut=empresa_sin_equipo.rut,
                contrato="CT-2026-003",
            ),
            format='json',
        )

        self.assertEqual(respuesta.status_code, status.HTTP_400_BAD_REQUEST)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.empresa, self.empresa)

    def test_cambio_del_plazo_global_recalcula_la_ventana_vigente(self):
        Ticket.objects.filter(pk=self.ticket.pk).update(
            fecha_creacion=timezone.now() - timedelta(minutes=20)
        )
        self.client.force_authenticate(user=self.admin)
        self.client.patch(
            '/api/configuracion/', {'minutos_edicion_ticket': 15}, format='json'
        )

        self.client.force_authenticate(user=self.inspector)
        bloqueado = self.client.patch(
            f'/api/tickets/{self.ticket.codigo}/',
            self._payload(descripcion="Fuera de la nueva ventana"),
            format='json',
        )
        self.assertEqual(bloqueado.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.admin)
        self.client.patch(
            '/api/configuracion/', {'minutos_edicion_ticket': 30}, format='json'
        )
        self.client.force_authenticate(user=self.inspector)
        permitido = self.client.patch(
            f'/api/tickets/{self.ticket.codigo}/',
            self._payload(descripcion="Dentro de la nueva ventana"),
            format='json',
        )
        self.assertEqual(permitido.status_code, status.HTTP_200_OK, permitido.data)

    def test_cambio_de_plazo_global_queda_registrado(self):
        ParametroSistema.objects.create(
            clave='MINUTOS_EDICION_TICKET', valor='30', descripcion='Plazo de edición'
        )
        self.client.force_authenticate(user=self.admin)

        respuesta = self.client.patch(
            '/api/configuracion/',
            {'minutos_edicion_ticket': 15},
            format='json',
        )

        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        self.assertEqual(ParametroSistema.objects.get(clave='MINUTOS_EDICION_TICKET').valor, '15')
        self.assertTrue(
            RegistroConfiguracion.objects.filter(
                clave='MINUTOS_EDICION_TICKET', valor_anterior='30', valor_nuevo='15',
                usuario=self.admin,
            ).exists()
        )
        fuera_rango = self.client.patch(
            '/api/configuracion/',
            {'minutos_edicion_ticket': 31},
            format='json',
        )
        self.assertEqual(fuera_rango.status_code, status.HTTP_400_BAD_REQUEST)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class RecordatoriosTicketsCommandTestCase(TestCase):
    def setUp(self):
        self.hoy = timezone.localdate()
        self.area = Area.objects.create(nombre="Obras Municipales")
        self.prioridad = Prioridad.objects.create(nombre="Normal", dias_habiles=5)
        self.empresa = Empresa.objects.create(rut="76123456-7", nombre="Constructora Test SpA")
        self.admin = Usuario.objects.create_user(
            email="admin-recordatorios@test.cl",
            password="password123",
            nombre="Administradora",
            rol=RolUsuario.ADMINISTRADOR,
        )

    def configurar(self, anticipacion=2, repetir=True, frecuencia=1):
        ParametroSistema.objects.update_or_create(
            clave="DIAS_ANTICIPACION_TICKET", defaults={"valor": str(anticipacion)},
        )
        ParametroSistema.objects.update_or_create(
            clave="REPETIR_AVISOS_TICKET", defaults={"valor": str(repetir)},
        )
        ParametroSistema.objects.update_or_create(
            clave="FRECUENCIA_RECORDATORIO_DIAS", defaults={"valor": str(frecuencia)},
        )

    def crear_ticket(self, dias_habiles):
        return Ticket.objects.create(
            codigo=f"FIS-{self.hoy.year}-{Ticket.objects.count() + 1:04d}",
            numero=Ticket.objects.count() + 1,
            anio=self.hoy.year,
            empresa=self.empresa,
            area=self.area,
            prioridad=self.prioridad,
            creado_por=self.admin,
            descripcion="Ticket para recordatorios",
            plazo_dias_habiles=dias_habiles,
            fecha_vencimiento=calcular_fecha_vencimiento(self.hoy, dias_habiles),
        )

    def recordatorios(self, ticket):
        return TicketActuacion.objects.filter(
            ticket=ticket, tipo=TipoActuacion.RECORDATORIO,
        )

    def test_repite_solo_al_cumplir_la_frecuencia_configurada(self):
        self.configurar(frecuencia=1)
        ticket = self.crear_ticket(2)

        call_command("emitir_recordatorios")
        self.assertEqual(self.recordatorios(ticket).count(), 1)

        call_command("emitir_recordatorios")
        self.assertEqual(self.recordatorios(ticket).count(), 1)

        self.recordatorios(ticket).update(
            created_at=timezone.localtime() - timedelta(days=1)
        )
        self.configurar(frecuencia=2)
        call_command("emitir_recordatorios")
        self.assertEqual(self.recordatorios(ticket).count(), 1)

        self.recordatorios(ticket).update(
            created_at=timezone.localtime() - timedelta(days=2)
        )
        call_command("emitir_recordatorios")
        self.assertEqual(self.recordatorios(ticket).count(), 2)

    def test_sin_repeticion_emite_un_solo_recordatorio(self):
        self.configurar(repetir=False)
        ticket = self.crear_ticket(2)

        call_command("emitir_recordatorios")
        self.assertEqual(self.recordatorios(ticket).count(), 1)

        self.recordatorios(ticket).update(
            created_at=timezone.localtime() - timedelta(days=10)
        )
        call_command("emitir_recordatorios")
        self.assertEqual(self.recordatorios(ticket).count(), 1)

    def test_respeta_los_dias_de_anticipacion(self):
        self.configurar(anticipacion=1)
        ticket = self.crear_ticket(2)

        call_command("emitir_recordatorios")
        self.assertEqual(self.recordatorios(ticket).count(), 0)
