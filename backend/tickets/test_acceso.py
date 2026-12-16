from datetime import timedelta
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib import admin
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import RequestFactory, override_settings
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.test import APITestCase

from configuracion.models import Area, Prioridad, DestinatarioNotificacion
from contratos.models import Empresa, Supervisor, Contrato, OrdenCompra
from usuarios.models import Usuario, RolUsuario
from .models import (
    Ticket, TicketActuacion, TicketAdjunto, TicketParticipante,
    Notificacion, EstadoTicket, TipoActuacion, TipoAdjunto,
    BorradorTicket, FotoBorrador,
)
from .servicios import registrar_actuacion_servicio, notificar_evento_servicio, calcular_fecha_vencimiento, crear_ticket_servicio


def _cerrar_archivo(respuesta):
    # Cerrar FileResponse dispara request_finished y cierra la conexión del TestCase.
    for cerrar in getattr(respuesta, '_resource_closers', []):
        cerrar()


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class AccesoTicketsTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.obras = Area.objects.create(nombre='Obras')
        cls.transito = Area.objects.create(nombre='Tránsito')
        cls.prioridad = Prioridad.objects.create(nombre='Normal', dias_habiles=5)
        cls.empresa = Empresa.objects.create(rut='76123456-7', nombre='Empresa Uno')
        cls.otra_empresa = Empresa.objects.create(rut='77123456-8', nombre='Empresa Dos')

        def usuario(nombre, rol, area=None, **atributos):
            return Usuario.objects.create_user(
                email=f'{nombre}@test.cl', nombre=nombre, rol=rol, area=area, **atributos,
            )

        cls.admin = usuario('admin', RolUsuario.ADMINISTRADOR)
        cls.creador = usuario('creador', RolUsuario.USUARIO_MUNICIPAL, cls.obras, is_staff=True)
        cls.colega = usuario('colega', RolUsuario.USUARIO_MUNICIPAL, cls.obras)
        cls.otro_creador = usuario('otro', RolUsuario.USUARIO_MUNICIPAL, cls.transito)
        cls.director = usuario('director', RolUsuario.DIRECTOR, cls.obras, is_staff=True)
        cls.sin_area = usuario('sin-area', RolUsuario.DIRECTOR, is_staff=True, is_superuser=True)
        cls.sup1 = usuario('sup1', RolUsuario.SUPERVISOR_EMPRESA)
        cls.sup2 = usuario('sup2', RolUsuario.SUPERVISOR_EMPRESA)
        cls.sup_otra = usuario('sup-otra', RolUsuario.SUPERVISOR_EMPRESA)
        cls.sin_perfil = usuario('sin-perfil', RolUsuario.SUPERVISOR_EMPRESA)
        cls.perfil1 = Supervisor.objects.create(usuario=cls.sup1, empresa=cls.empresa)
        cls.perfil2 = Supervisor.objects.create(usuario=cls.sup2, empresa=cls.empresa)
        cls.perfil_otra = Supervisor.objects.create(usuario=cls.sup_otra, empresa=cls.otra_empresa)
        hoy = timezone.localdate()
        cls.contrato = Contrato.objects.create(
            codigo='CT-UNO', nombre='Contrato Uno', empresa=cls.empresa,
            fecha_inicio=hoy - timedelta(days=5), fecha_termino=hoy + timedelta(days=30),
        )
        cls.otro_contrato = Contrato.objects.create(
            codigo='CT-DOS', nombre='Contrato Dos', empresa=cls.otra_empresa,
            fecha_inicio=hoy - timedelta(days=5), fecha_termino=hoy + timedelta(days=30),
        )
        cls.orden = OrdenCompra.objects.create(
            contrato=cls.otro_contrato, codigo='OC-DOS', monto=100, fecha=hoy,
        )

        def ticket(numero, area, creador, contrato, supervisor):
            registro = Ticket.objects.create(
                codigo=f'FIS-2026-{numero:04d}', numero=numero, anio=2026,
                empresa=contrato.empresa, area=area, creado_por=creador,
                contrato=contrato, supervisor=supervisor, prioridad=cls.prioridad,
                descripcion=f'Observación {numero}', fecha_observacion=hoy,
                plazo_dias_habiles=5, fecha_vencimiento=hoy + timedelta(days=7),
            )
            TicketActuacion.objects.create(
                ticket=registro, usuario=creador, tipo=TipoActuacion.CREACION,
                contenido=registro.descripcion, estado_nuevo=EstadoTicket.ABIERTO,
            )
            return registro

        cls.t1 = ticket(1, cls.obras, cls.creador, cls.contrato, cls.perfil1)
        cls.t2 = ticket(2, cls.transito, cls.otro_creador, cls.contrato, cls.perfil2)
        cls.t3 = ticket(3, cls.obras, cls.creador, cls.otro_contrato, cls.perfil_otra)
        cls.t4 = ticket(4, cls.transito, cls.otro_creador, cls.otro_contrato, cls.perfil_otra)

    def test_listados_y_reportes_respetan_area_y_empresa(self):
        casos = (
            (self.creador, {self.t1.codigo, self.t3.codigo}),
            (self.director, {self.t1.codigo, self.t2.codigo, self.t3.codigo, self.t4.codigo}),
            (self.sin_area, {self.t1.codigo, self.t2.codigo, self.t3.codigo, self.t4.codigo}),
            (self.sup2, {self.t1.codigo, self.t2.codigo}),
            (self.sin_perfil, set()),
            (self.admin, {self.t1.codigo, self.t2.codigo, self.t3.codigo, self.t4.codigo}),
        )
        for usuario, esperados in casos:
            self.client.force_authenticate(usuario)
            for ruta in ('/api/tickets/', '/api/v1/tickets/', '/api/tickets/reporte/?alcance=detalle', '/api/actuaciones/'):
                with self.subTest(usuario=usuario.nombre, ruta=ruta):
                    respuesta = self.client.get(ruta)
                    self.assertEqual(respuesta.status_code, 200)
                    resultados = respuesta.data['results']
                    codigos = {
                        fila['ticket']['codigo'] if 'ticket' in fila else fila['codigo']
                        for fila in resultados
                    }
                    self.assertEqual(codigos, esperados)

    def test_dashboard_no_filtra_datos_de_otra_area_o_empresa(self):
        for usuario, esperados in (
            (self.director, {self.t1.codigo, self.t2.codigo, self.t3.codigo, self.t4.codigo}),
            (self.sin_area, {self.t1.codigo, self.t2.codigo, self.t3.codigo, self.t4.codigo}),
            (self.sup2, {self.t1.codigo, self.t2.codigo}),
            (self.sin_perfil, set()),
        ):
            self.client.force_authenticate(usuario)
            for ruta in ('/api/dashboard/', '/api/tickets/resumen/'):
                with self.subTest(usuario=usuario.nombre, ruta=ruta):
                    respuesta = self.client.get(ruta)
                    self.assertEqual(respuesta.status_code, 200)
                    self.assertEqual(respuesta.data['total'], len(esperados))
                    self.assertEqual({t['codigo'] for t in respuesta.data['proximos_vencer']}, esperados)
                    self.assertEqual({a['ticket']['codigo'] for a in respuesta.data['actividad_reciente']}, esperados)

    def test_filtros_no_amplian_el_alcance(self):
        for usuario, filtros in (
            (self.creador, {'area_id': self.transito.pk}),
            (self.sup2, {'empresa': self.otra_empresa.rut}),
        ):
            self.client.force_authenticate(usuario)
            for ruta in ('/api/tickets/', '/api/tickets/reporte/', '/api/dashboard/'):
                with self.subTest(usuario=usuario.nombre, ruta=ruta):
                    # El reporte acepta el nombre del área como filtro.
                    params = {'area': self.transito.nombre} if 'area_id' in filtros and 'reporte' in ruta else filtros
                    respuesta = self.client.get(ruta, params)
                    self.assertEqual(respuesta.status_code, 200)
                    self.assertEqual(respuesta.data.get('count', respuesta.data.get('total')), 0)

    def test_detalle_y_acciones_ajenos_no_son_accesibles_por_codigo_o_id(self):
        actuaciones = TicketActuacion.objects.count()
        for usuario, ajeno in ((self.creador, self.t2), (self.sup2, self.t3), (self.sin_perfil, self.t1)):
            self.client.force_authenticate(usuario)
            for identificador in (ajeno.codigo, str(ajeno.pk)):
                with self.subTest(usuario=usuario.nombre, identificador=identificador):
                    self.assertEqual(self.client.get(f'/api/tickets/{identificador}/').status_code, 404)
                    for accion in ('actuaciones', 'conformidad', 'conformity', 'cerrar', 'close', 'reabrir', 'reopen'):
                        respuesta = self.client.post(f'/api/tickets/{identificador}/{accion}/', {
                            'tipo': 'COMENTARIO', 'texto': 'Intento ajeno',
                        })
                        self.assertEqual(respuesta.status_code, 404, accion)
        self.assertEqual(TicketActuacion.objects.count(), actuaciones)
        self.t2.refresh_from_db()
        self.assertEqual(self.t2.estado, EstadoTicket.ABIERTO)

    def test_supervisor_no_asignado_responde_por_su_empresa(self):
        self.client.force_authenticate(self.sup2)
        self.assertTrue(self.client.get(f'/api/tickets/{self.t1.codigo}/').data['puede_participar'])
        respuesta = self.client.post(f'/api/tickets/{self.t1.codigo}/actuaciones/', {
            'tipo': 'RESPUESTA', 'texto': 'Responde otro supervisor de la empresa',
        })
        self.assertEqual(respuesta.status_code, 201)
        self.assertEqual(respuesta.data['autor']['id'], self.sup2.pk)
        self.t1.refresh_from_db()
        self.assertEqual(self.t1.estado, EstadoTicket.RESPONDIDO)

    def test_colega_puede_ver_pero_solo_creador_director_y_admin_intervienen(self):
        self.client.force_authenticate(self.colega)
        self.assertFalse(self.client.get(f'/api/tickets/{self.t1.codigo}/').data['puede_participar'])
        self.assertEqual(self.client.post(f'/api/tickets/{self.t1.codigo}/actuaciones/', {
            'tipo': 'COMENTARIO', 'texto': 'No autorizado',
        }).status_code, 403)
        for usuario in (self.creador, self.director, self.admin):
            self.client.force_authenticate(usuario)
            respuesta = self.client.post(f'/api/tickets/{self.t1.codigo}/actuaciones/', {
                'tipo': 'COMENTARIO', 'texto': 'Comentario autorizado',
            })
            self.assertEqual(respuesta.status_code, 201)

    def test_servicio_tambien_rechaza_participantes_fuera_de_alcance(self):
        for usuario in (self.otro_creador, self.sup_otra, self.colega):
            with self.subTest(usuario=usuario.nombre), self.assertRaises(PermissionDenied):
                registrar_actuacion_servicio(self.t1, usuario, 'COMENTARIO', 'Intento directo')

    def test_supervisor_no_puede_registrar_conformidad_aunque_ya_este_conforme(self):
        self.t1.estado = EstadoTicket.SUBSANADO_CONFORME
        self.t1.save()
        self.client.force_authenticate(self.sup2)
        respuesta = self.client.post(f'/api/tickets/{self.t1.codigo}/actuaciones/', {
            'tipo': 'CONFORMIDAD', 'texto': 'No corresponde al supervisor',
        })
        self.assertEqual(respuesta.status_code, 403)
        self.assertFalse(self.t1.actuaciones.filter(tipo=TipoActuacion.CONFORMIDAD).exists())

    def test_creacion_no_permite_otra_area_ni_cuentas_sin_area(self):
        datos = {
            'empresa_id': self.empresa.pk, 'prioridad': 'Normal',
            'fecha_observacion': timezone.localdate().isoformat(), 'descripcion': 'Nueva observación',
            'direccion': 'Av. Principal 456', 'area_id': self.transito.pk,
        }
        self.client.force_authenticate(self.creador)
        self.assertEqual(self.client.post('/api/tickets/', datos).status_code, 403)
        datos.pop('area_id')
        respuesta = self.client.post('/api/tickets/', datos)
        self.assertEqual(respuesta.status_code, 201)
        self.assertEqual(Ticket.objects.get(pk=respuesta.data['id']).area, self.obras)
        inspector_sin_area = Usuario.objects.create_user(
            email='inspector-sin-area@test.cl', nombre='Inspector sin área',
            rol=RolUsuario.USUARIO_MUNICIPAL,
        )
        self.client.force_authenticate(inspector_sin_area)
        self.assertEqual(self.client.post('/api/tickets/', datos).status_code, 403)

    def test_area_inactiva_no_concede_acceso(self):
        self.obras.activo = False
        self.obras.save()
        self.creador.refresh_from_db()
        self.client.force_authenticate(self.creador)
        self.assertEqual(self.client.get('/api/tickets/').data['count'], 0)
        self.assertEqual(self.client.get(f'/api/tickets/{self.t1.codigo}/').status_code, 404)

    def test_borradores_solo_autor_y_administrador(self):
        self.t1.es_borrador = True
        self.t1.save()
        for usuario, esperado in ((self.creador, 200), (self.admin, 200), (self.colega, 404), (self.director, 404), (self.sup2, 404)):
            self.client.force_authenticate(usuario)
            self.assertEqual(self.client.get(f'/api/tickets/{self.t1.codigo}/').status_code, esperado)

    def test_reasignacion_revoca_acceso_y_notificaciones_antiguas(self):
        TicketParticipante.objects.create(ticket=self.t1, usuario=self.creador, rol='creador')
        notificacion = Notificacion.objects.create(usuario=self.creador, ticket=self.t1, tipo='comentario', texto='Anterior')
        self.creador.area = self.transito
        self.creador.save()
        self.client.force_authenticate(self.creador)
        self.assertEqual(self.client.get(f'/api/tickets/{self.t1.codigo}/').status_code, 404)
        self.assertEqual(self.client.get('/api/notificaciones/').data['no_leidas'], 0)
        self.client.post('/api/notificaciones/marcar-leidas/', {'ids': [notificacion.pk]}, format='json')
        notificacion.refresh_from_db()
        self.assertFalse(notificacion.leida)
        Notificacion.objects.filter(usuario=self.creador).delete()
        notificar_evento_servicio(self.t1, 'comentario', 'Nuevo evento')
        self.assertFalse(Notificacion.objects.filter(usuario=self.creador).exists())

    def test_supervisor_reasignado_o_inactivo_no_conserva_acceso(self):
        self.perfil2.empresa = self.otra_empresa
        self.perfil2.save()
        self.sup2.refresh_from_db()
        self.client.force_authenticate(self.sup2)
        self.assertEqual(self.client.get(f'/api/tickets/{self.t1.codigo}/').status_code, 404)
        self.assertEqual(self.client.get(f'/api/tickets/{self.t3.codigo}/').status_code, 200)
        self.perfil2.activo = False
        self.perfil2.save()
        self.sup2.refresh_from_db()
        self.assertEqual(self.client.get('/api/tickets/').data['count'], 0)

    def test_catalogo_areas_respeta_alcance_y_staff_no_permite_modificarlo(self):
        self.client.force_authenticate(self.creador)
        self.assertEqual([a['id'] for a in self.client.get('/api/configuracion/areas/').data], [self.obras.pk])
        self.assertEqual(self.client.get(f'/api/configuracion/areas/{self.transito.pk}/').status_code, 404)
        self.assertEqual(self.client.patch(f'/api/configuracion/areas/{self.obras.pk}/', {'nombre': 'Cambio'}).status_code, 403)
        self.client.force_authenticate(self.director)
        self.assertEqual(
            {a['id'] for a in self.client.get('/api/configuracion/areas/').data},
            {self.obras.pk, self.transito.pk},
        )
        self.assertEqual(self.client.patch(f'/api/configuracion/areas/{self.obras.pk}/', {'nombre': 'Cambio'}).status_code, 200)
        self.client.force_authenticate(self.sin_perfil)
        self.assertEqual(self.client.get('/api/configuracion/areas/').data, [])

    def test_director_ve_y_actua_en_tickets_de_otra_area(self):
        self.client.force_authenticate(self.director)
        detalle = self.client.get(f'/api/tickets/{self.t2.codigo}/')
        self.assertEqual(detalle.status_code, 200)
        self.assertTrue(detalle.data['puede_participar'])
        self.assertTrue(detalle.data['puede_editar'])
        respuesta = self.client.post(f'/api/tickets/{self.t2.codigo}/actuaciones/', {
            'tipo': 'COMENTARIO', 'texto': 'Comentario del director en otra área',
        })
        self.assertEqual(respuesta.status_code, 201)

    def test_director_sin_area_ve_y_crea_en_cualquier_area(self):
        self.client.force_authenticate(self.sin_area)
        self.assertEqual(self.client.get('/api/tickets/').data['count'], 4)
        respuesta = self.client.post('/api/tickets/', {
            'empresa_id': self.empresa.pk, 'prioridad': 'Normal',
            'fecha_observacion': timezone.localdate().isoformat(),
            'descripcion': 'Ticket creado sin área asignada',
            'direccion': 'Av. Principal 456', 'area_id': self.transito.pk,
        }, format='json')
        self.assertEqual(respuesta.status_code, 201)
        self.assertEqual(Ticket.objects.get(pk=respuesta.data['id']).area, self.transito)

    def test_director_recibe_avisos_de_tickets_de_otra_area(self):
        TicketParticipante.objects.create(ticket=self.t2, usuario=self.director, rol='municipal')
        notificar_evento_servicio(self.t2, TipoActuacion.COMENTARIO, 'Aviso', actor=self.otro_creador)
        self.assertTrue(Notificacion.objects.filter(ticket=self.t2, usuario=self.director).exists())

    def test_supervisores_ven_contratos_y_ordenes_solo_de_su_empresa(self):
        otro = Contrato.objects.create(
            codigo='CT-UNO-ANTERIOR', nombre='Contrato anterior', empresa=self.empresa,
             fecha_inicio=timezone.localdate() - timedelta(days=90),
            fecha_termino=timezone.localdate() - timedelta(days=60),
        )
        self.client.force_authenticate(self.sup1)
        self.assertEqual({c['codigo'] for c in self.client.get('/api/contratos/').data}, {self.contrato.codigo, otro.codigo})
        self.assertEqual(self.client.get(f'/api/contratos/{otro.codigo}/').status_code, 200)
        for ruta in (
            f'/api/contratos/{self.otro_contrato.codigo}/',
            f'/api/contratos/{self.otro_contrato.pk}/ordenes-compra/',
            f'/api/contratos/{self.otro_contrato.pk}/ordenes-compra/{self.orden.pk}/',
            f'/api/empresas/{self.otra_empresa.pk}/',
        ):
            self.assertEqual(self.client.get(ruta).status_code, 404, ruta)
        self.assertEqual(self.client.patch(f'/api/contratos/{self.contrato.codigo}/', {'nombre': 'Cambio'}).status_code, 403)
        self.client.force_authenticate(self.sin_perfil)
        for ruta in ('/api/contratos/', '/api/auth/empresas/', '/api/auth/supervisores/'):
            self.assertEqual(self.client.get(ruta).data, [], ruta)

    @patch('tickets.dashboard_views.generar_pdf_listado_tickets', return_value=b'%PDF-reporte')
    @patch('tickets.dashboard_views.generar_pdf_timeline_ticket', return_value=b'%PDF-expediente')
    def test_pdfs_respetan_el_mismo_alcance(self, timeline, listado):
        self.client.force_authenticate(self.creador)
        self.assertEqual(self.client.get(f'/api/tickets/{self.t2.codigo}/timeline.pdf').status_code, 404)
        timeline.assert_not_called()
        self.assertEqual(self.client.get(f'/api/tickets/{self.t1.codigo}/timeline.pdf').status_code, 200)
        self.assertEqual(self.client.get('/api/reportes/tickets.pdf').status_code, 200)
        self.assertEqual(set(listado.call_args.kwargs['tickets_qs'].values_list('pk', flat=True)), {self.t1.pk, self.t3.pk})

    def test_enlaces_publicos_director_y_admin(self):
        self.client.force_authenticate(self.director)
        self.assertEqual(self.client.post(f'/api/tickets/{self.t2.codigo}/enlace-consulta/').status_code, 200)
        self.assertEqual(self.client.post(f'/api/tickets/{self.t1.codigo}/enlace-consulta/').status_code, 200)
        self.client.force_authenticate(self.creador)
        self.assertEqual(self.client.post(f'/api/tickets/{self.t1.codigo}/enlace-consulta/').status_code, 403)

    def test_archivos_privados_y_consulta_publica_firmada(self):
        with TemporaryDirectory() as directorio, override_settings(MEDIA_ROOT=directorio):
            adjunto = TicketAdjunto.objects.create(
                ticket=self.t1, tipo=TipoAdjunto.FOTOGRAFIA, nombre_archivo='evidencia.png',
                subido_por=self.creador,
                archivo=SimpleUploadedFile('evidencia.png', b'imagen'),
            )
            ruta = adjunto.archivo.url
            for usuario, esperado in ((self.creador, 200), (self.sup2, 200), (self.otro_creador, 404), (None, 404)):
                self.client.force_authenticate(usuario)
                respuesta = self.client.get(ruta)
                self.assertEqual(respuesta.status_code, esperado)
                _cerrar_archivo(respuesta)

            self.client.force_authenticate(self.admin)
            token = self.client.post(f'/api/tickets/{self.t1.codigo}/enlace-consulta/').data['token']
            self.client.force_authenticate(None)
            consulta = self.client.get(f'/api/consulta/{token}/')
            self.assertEqual(consulta.status_code, 200)
            url_publica = consulta.data['fotos'][0]['archivo']
            self.assertIn('?acceso=', url_publica)
            respuesta = self.client.get(url_publica)
            self.assertEqual(respuesta.status_code, 200)
            _cerrar_archivo(respuesta)
            self.assertEqual(self.client.get(f'/api/consulta/{token}/').status_code, 404)
            self.assertEqual(self.client.get(f'{ruta}?acceso=firma-invalida').status_code, 404)
            with patch('django.core.signing.time.time', return_value=timezone.now().timestamp() + 901):
                self.assertEqual(self.client.get(url_publica).status_code, 404)

    def test_archivos_borrador_solo_propietario_y_admin(self):
        with TemporaryDirectory() as directorio, override_settings(MEDIA_ROOT=directorio):
            borrador = BorradorTicket.objects.create(usuario=self.creador, datos={})
            foto = FotoBorrador.objects.create(
                borrador=borrador, nombre_original='borrador.png', tamano=4,
                archivo=SimpleUploadedFile('borrador.png', b'foto'),
            )
            for usuario, esperado in ((self.creador, 200), (self.admin, 200), (self.colega, 404), (None, 404)):
                self.client.force_authenticate(usuario)
                respuesta = self.client.get(foto.archivo.url)
                self.assertEqual(respuesta.status_code, esperado)
                _cerrar_archivo(respuesta)

    def test_staff_sin_rol_administrador_no_elude_alcance_en_django_admin(self):
        request = RequestFactory().get('/admin/tickets/ticket/')
        request.user = self.sin_area
        self.assertFalse(admin.site._registry[Ticket].has_view_permission(request))

    def _accion(self, usuario, accion, **datos):
        self.client.force_authenticate(usuario)
        return self.client.post(f'/api/tickets/{self.t1.codigo}/{accion}/', datos)

    def test_filtro_identifica_autor_real_y_conserva_respuestas_de_cuentas_inactivas(self):
        self._accion(self.sup2, 'actuaciones', tipo='RESPUESTA', texto='Respondió el segundo supervisor')
        self.client.force_authenticate(self.sup1)
        self.client.post(f'/api/tickets/{self.t2.codigo}/actuaciones/', {'tipo': 'RESPUESTA', 'texto': 'Otra área'})
        self.perfil2.empresa = self.otra_empresa
        self.perfil2.save()
        self.sup2.is_active = False
        self.sup2.save()
        self.client.force_authenticate(self.creador)
        catalogo = self.client.get('/api/supervisores-respuesta/').data
        self.assertEqual([s['id'] for s in catalogo], [self.sup2.pk])
        for ruta in ('/api/tickets/', '/api/tickets/reporte/', '/api/dashboard/'):
            respuesta = self.client.get(ruta, {'supervisor': str(self.sup2.pk)})
            self.assertEqual(respuesta.status_code, 200)
            self.assertEqual(respuesta.data.get('count', respuesta.data.get('total')), 1)
        self.assertEqual(self.client.get('/api/tickets/', {'supervisor': str(self.sup1.pk)}).data['count'], 0)
        detalle = self.client.get(f'/api/tickets/{self.t1.codigo}/').data
        self.assertEqual(detalle['respondido_por'][0]['id'], self.sup2.pk)
        respuesta = next(a for a in detalle['actuaciones'] if a['tipo'] == 'RESPUESTA')
        self.assertEqual(respuesta['autor']['empresa'], self.empresa.nombre)

    def test_avisos_dinamicos_deduplican_y_respetan_bajas_y_alcance(self):
        for correo in (self.sup2.email.upper(), self.creador.email.upper(), self.otro_creador.email, 'seguimiento@municipio.cl'):
            DestinatarioNotificacion.objects.create(
                nombre='Avisos', correo=correo, area=self.obras,
            )
        DestinatarioNotificacion.objects.create(
            nombre='Empresa Uno', correo='empresa@municipio.cl', empresa=self.empresa,
        )
        DestinatarioNotificacion.objects.create(
            nombre='Otra área', correo='transito@municipio.cl', area=self.transito,
        )
        DestinatarioNotificacion.objects.create(
            nombre='Otra empresa', correo='otra-empresa@municipio.cl', empresa=self.otra_empresa,
        )
        DestinatarioNotificacion.objects.create(
            nombre='Sin alcance', correo='sin-alcance@municipio.cl',
        )
        with self.captureOnCommitCallbacks(execute=True):
            notificar_evento_servicio(self.t1, TipoActuacion.CREACION, 'Creación', actor=self.creador)
        correos = [c.lower() for c in mail.outbox[-1].bcc]
        self.assertEqual(
            set(correos),
            {self.sup1.email, self.sup2.email, 'seguimiento@municipio.cl', 'empresa@municipio.cl'},
        )
        self.assertEqual(len(correos), len(set(correos)))
        nuevo = Usuario.objects.create_user(email='nuevo-supervisor@test.cl', nombre='Nuevo', rol=RolUsuario.SUPERVISOR_EMPRESA)
        Supervisor.objects.create(usuario=nuevo, empresa=self.empresa)
        self.perfil1.activo = False
        self.perfil1.save()
        self.sup2.is_active = False
        self.sup2.save()
        DestinatarioNotificacion.objects.create(
            nombre='Antiguo', correo=self.sup1.email, area=self.obras,
        )
        with self.captureOnCommitCallbacks(execute=True):
            notificar_evento_servicio(self.t1, TipoActuacion.RECORDATORIO, 'Recordatorio', actor=self.creador)
        correos = {c.lower() for c in mail.outbox[-1].bcc}
        self.assertEqual(
            correos,
            {nuevo.email, 'seguimiento@municipio.cl', 'empresa@municipio.cl'},
        )
        self.assertTrue(Notificacion.objects.filter(usuario=nuevo, tipo=TipoActuacion.RECORDATORIO).exists())

    @override_settings(DEBUG=True, EMAIL_REDIRECT_TO='prueba@test.cl')
    def test_correos_salientes_se_redirigen_al_destinatario_de_prueba(self):
        with self.captureOnCommitCallbacks(execute=True):
            notificar_evento_servicio(self.t1, TipoActuacion.CREACION, 'Creación', actor=self.creador)
        self.assertEqual(mail.outbox[-1].bcc, ['prueba@test.cl'])

    def test_correo_no_se_envia_si_la_transaccion_se_revierte(self):
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                notificar_evento_servicio(self.t1, TipoActuacion.CREACION, 'Creación', actor=self.creador)
                raise RuntimeError
        self.assertFalse(mail.outbox)

    def test_cuenta_con_respuestas_se_desactiva_sin_borrar_su_autoria(self):
        Ticket.objects.filter(supervisor=self.perfil2).update(supervisor=None)
        self._accion(self.sup2, 'actuaciones', tipo='RESPUESTA', texto='Autor conservado')
        self.client.force_authenticate(self.admin)
        respuesta = self.client.delete(f'/api/configuracion/admin/usuarios/{self.sup2.pk}/')
        self.assertEqual(respuesta.status_code, 400)
        self.assertTrue(self.t1.actuaciones.filter(usuario=self.sup2, tipo=TipoActuacion.RESPUESTA_EMPRESA).exists())

    def test_equipo_automatico_sin_supervisor_individual_y_referencia_historica(self):
        hoy = timezone.localdate()
        self.contrato.fecha_termino = hoy - timedelta(days=1)
        self.contrato.save()
        self.client.force_authenticate(self.admin)
        respuesta = self.client.post('/api/contratos/', {
            'codigo': 'CT-EQUIPO', 'nombre': 'Equipo automático', 'empresa_rut': self.empresa.rut,
            'fecha_inicio': hoy.isoformat(), 'fecha_termino': (hoy + timedelta(days=30)).isoformat(),
        }, format='json')
        self.assertEqual(respuesta.status_code, 201)
        self.assertNotIn('supervisor_id', respuesta.data)
        self.assertEqual({s['id'] for s in respuesta.data['supervisores_empresa']}, {self.perfil1.pk, self.perfil2.pk})
        self.client.force_authenticate(self.creador)
        respuesta = self.client.post('/api/tickets/', {
            'empresa_id': self.empresa.pk, 'prioridad': 'Normal', 'descripcion': 'Sin asignación individual',
            'fecha_observacion': hoy.isoformat(), 'direccion': 'Calle Uno 1',
        }, format='json')
        self.assertEqual(respuesta.status_code, 201)
        ticket = Ticket.objects.get(pk=respuesta.data['id'])
        self.assertIsNone(ticket.supervisor_id)
        self.assertEqual({s['id'] for s in respuesta.data['supervisores_empresa']}, {self.perfil1.pk, self.perfil2.pk})
        self.assertEqual(set(ticket.notificaciones.values_list('usuario_id', flat=True)), {self.sup1.pk, self.sup2.pk})
        self.client.force_authenticate(self.sup2)
        self.assertEqual(self.client.get(f'/api/tickets/{ticket.codigo}/').status_code, 200)
        self.assertEqual(self.client.get(f'/api/tickets/{ticket.codigo}/timeline.pdf').status_code, 200)
        self.t1.refresh_from_db()
        self.assertEqual(self.t1.supervisor_id, self.perfil1.pk)

    def test_emision_exige_perfil_y_cuenta_activos_de_la_empresa(self):
        self.perfil1.activo = False
        self.perfil1.save()
        self.sup2.is_active = False
        self.sup2.save()
        self.client.force_authenticate(self.creador)
        respuesta = self.client.post('/api/tickets/', {
            'empresa_id': self.empresa.pk, 'prioridad': 'Normal', 'descripcion': 'No debe emitirse',
            'fecha_observacion': timezone.localdate().isoformat(), 'direccion': 'Calle Uno 1',
        }, format='json')
        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('no cuenta con supervisores activos', str(respuesta.data['detail']))
        self.assertEqual(Ticket.objects.count(), 4)
        catalogo = self.client.get('/api/auth/supervisores/', {'empresa_id': self.empresa.pk})
        self.assertEqual(catalogo.data, [])
        with self.assertRaises(ValidationError):
            crear_ticket_servicio(
                creador=self.creador, empresa=self.empresa, area=self.obras, prioridad=self.prioridad,
                descripcion='Validación del servicio', fecha_observacion=timezone.localdate(),
            )

    def test_borrador_sin_equipo_y_validacion_al_emitir(self):
        Supervisor.objects.filter(empresa=self.empresa).update(activo=False)
        self.client.force_authenticate(self.creador)
        datos = {
            'empresa_id': self.empresa.pk, 'prioridad': 'Normal', 'descripcion': 'Borrador sin equipo',
            'fecha_observacion': timezone.localdate().isoformat(), 'direccion': 'Calle Uno 1',
            'es_borrador': True,
        }
        respuesta = self.client.post('/api/tickets/', datos, format='json')
        self.assertEqual(respuesta.status_code, 201)
        borrador = Ticket.objects.get(pk=respuesta.data['id'])
        self.assertTrue(borrador.es_borrador)
        self.assertFalse(borrador.notificaciones.exists())
        borrador.es_borrador = False
        from django.core.exceptions import ValidationError as ErrorModelo
        with self.assertRaises(ErrorModelo):
            borrador.full_clean()
        datos['es_borrador'] = False
        self.assertEqual(self.client.post('/api/tickets/', datos, format='json').status_code, 400)
        Supervisor.objects.filter(pk=self.perfil1.pk).update(activo=True)
        self.assertEqual(self.client.post('/api/tickets/', datos, format='json').status_code, 201)

    def test_integracion_contrato_plazo_prioridad_cierre_y_renovacion(self):
        hoy = timezone.localdate()
        self.contrato.dias_respuesta_ticket = 90
        self.contrato.save()
        self.prioridad.dias_habiles = 2
        self.prioridad.save()
        datos_ticket = {
            'empresa_id': self.empresa.pk, 'prioridad': 'Normal',
            'fecha_observacion': hoy.isoformat(), 'descripcion': 'Validación integrada',
            'direccion': 'Calle Uno 1',
        }
        self.client.force_authenticate(self.creador)
        respuesta = self.client.post('/api/tickets/', datos_ticket, format='json')
        self.assertEqual(respuesta.status_code, 201)
        ticket = Ticket.objects.get(pk=respuesta.data['id'])
        self.assertEqual(ticket.plazo_dias_habiles, 2)
        self.assertEqual(ticket.fecha_vencimiento, calcular_fecha_vencimiento(hoy, 2))
        self.creador.puede_modificar_contratos = True
        self.creador.save(update_fields=['puede_modificar_contratos'])
        nuevo_termino = self.contrato.fecha_termino + timedelta(days=10)
        self.assertEqual(self.client.patch(f'/api/contratos/{self.contrato.codigo}/', {
            'fecha_termino': nuevo_termino.isoformat(),
        }, format='json').status_code, 200)
        self.prioridad.dias_habiles = 9
        self.prioridad.save()
        ticket.refresh_from_db()
        self.assertEqual(ticket.plazo_dias_habiles, 2)
        for usuario, accion, datos in (
            (self.sup2, 'actuaciones', {'tipo': 'RESPUESTA', 'texto': 'Reparado'}),
            (self.creador, 'conformidad', {}), (self.director, 'cerrar', {}),
            (self.admin, 'reabrir', {}), (self.sup2, 'actuaciones', {'tipo': 'RESPUESTA', 'texto': 'Reparado de nuevo'}),
            (self.creador, 'conformidad', {}), (self.admin, 'cerrar', {}),
        ):
            self.client.force_authenticate(usuario)
            self.assertIn(self.client.post(f'/api/tickets/{ticket.codigo}/{accion}/', datos).status_code, (200, 201))
        futuro = nuevo_termino + timedelta(days=1)
        with patch('django.utils.timezone.localdate', return_value=futuro):
            self.client.force_authenticate(self.admin)
            respuesta = self.client.post('/api/contratos/', {
                'codigo': 'CT-RENOVADO', 'nombre': 'Renovación', 'empresa_rut': self.empresa.rut,
                'supervisor_id': self.perfil1.pk, 'fecha_inicio': futuro.isoformat(),
                'fecha_termino': (futuro + timedelta(days=60)).isoformat(),
            }, format='json')
            self.assertEqual(respuesta.status_code, 201)
            self.client.force_authenticate(self.creador)
            datos_ticket['fecha_observacion'] = futuro.isoformat()
            respuesta = self.client.post('/api/tickets/', datos_ticket, format='json')
            self.assertEqual(respuesta.status_code, 201)
            self.assertEqual(respuesta.data['contrato'], 'CT-RENOVADO')
            nuevo_codigo = respuesta.data['codigo']
            self.client.force_authenticate(self.otro_creador)
            self.assertEqual(self.client.get(f'/api/tickets/{nuevo_codigo}/').status_code, 404)
            self.client.force_authenticate(self.sup2)
            self.assertEqual(self.client.get(f'/api/tickets/{nuevo_codigo}/').status_code, 200)
            self.assertEqual(self.client.get(f'/api/tickets/{ticket.codigo}/').status_code, 200)
        ticket.refresh_from_db()
        self.assertEqual(ticket.contrato_id, self.contrato.pk)
        self.assertEqual(ticket.estado, EstadoTicket.CERRADO)

    def test_creador_director_y_admin_conforman_y_cierran_sin_permiso_generico(self):
        for usuario in (self.creador, self.director, self.admin):
            with self.subTest(usuario=usuario.nombre):
                usuario.puede_dar_conformidad = False
                usuario.is_staff = False
                usuario.save()
                self.t1.estado = EstadoTicket.RESPONDIDO
                self.t1.fecha_subsanado = None
                self.t1.save()
                self.client.force_authenticate(usuario)
                detalle = self.client.get(f'/api/tickets/{self.t1.codigo}/').data
                self.assertIn('CONFORMIDAD', detalle['acciones_permitidas'])
                self.assertEqual(self._accion(usuario, 'conformidad').status_code, 200)
                self.assertEqual(self._accion(usuario, 'cerrar').status_code, 200)

    def test_permiso_generico_y_staff_no_habilitan_a_otros_usuarios(self):
        for usuario in (self.colega, self.sup2):
            with self.subTest(usuario=usuario.nombre):
                usuario.puede_dar_conformidad = True
                usuario.is_staff = True
                usuario.save()
                self.assertEqual(self._accion(usuario, 'conformidad').status_code, 403)
                self.assertEqual(self._accion(usuario, 'cerrar').status_code, 403)

    def test_conformidad_exige_respuesta_pendiente_de_revision(self):
        for estado in (
            EstadoTicket.ABIERTO,
            EstadoTicket.REQUIERE_NUEVA_SUBSANACION,
            EstadoTicket.VENCIDO,
        ):
            with self.subTest(estado=estado):
                self.t1.estado = estado
                self.t1.save()
                self.assertEqual(self._accion(self.creador, 'conformidad').status_code, 400)
                detalle = self.client.get(f'/api/tickets/{self.t1.codigo}/').data
                self.assertNotIn('CONFORMIDAD', detalle['acciones_permitidas'])

        self.assertEqual(self._accion(self.sup2, 'actuaciones', tipo='RESPUESTA', texto='Reparado').status_code, 201)
        self.client.force_authenticate(self.creador)
        detalle = self.client.get(f'/api/tickets/{self.t1.codigo}/').data
        self.assertIn('CONFORMIDAD', detalle['acciones_permitidas'])
        self.assertEqual(self._accion(self.creador, 'conformidad').status_code, 200)

    def test_nuevo_ciclo_exige_otra_respuesta_antes_de_conformar(self):
        self.assertEqual(self._accion(self.sup2, 'actuaciones', tipo='RESPUESTA', texto='Primera respuesta').status_code, 201)
        self.assertEqual(self._accion(self.creador, 'actuaciones', tipo='SOLICITUD_SUBSANACION', texto='Falta antecedente').status_code, 201)
        self.assertEqual(self._accion(self.creador, 'conformidad').status_code, 400)
        self.assertEqual(self._accion(self.sup2, 'actuaciones', tipo='RESPUESTA', texto='Antecedente completado').status_code, 201)
        self.assertEqual(self._accion(self.creador, 'conformidad').status_code, 200)

    def test_reapertura_exige_nueva_conformidad_y_conserva_historial(self):
        self.assertEqual(self._accion(self.admin, 'cerrar').status_code, 400)
        self.assertEqual(self._accion(self.sup2, 'actuaciones', tipo='RESPUESTA', texto='Reparado').status_code, 201)
        self.assertEqual(self._accion(self.creador, 'conformidad').status_code, 200)
        self.assertEqual(self._accion(self.creador, 'conformidad').status_code, 400)
        self.assertEqual(self._accion(self.director, 'cerrar').status_code, 200)
        self.assertEqual(self._accion(self.admin, 'cerrar').status_code, 400)
        self.assertEqual(self._accion(self.admin, 'reabrir').status_code, 200)
        self.t1.refresh_from_db()
        for campo in ('fecha_subsanado', 'subsanado_por_id', 'fecha_cierre', 'cerrado_por_id'):
            self.assertIsNone(getattr(self.t1, campo))
        self.assertEqual(self._accion(self.admin, 'cerrar').status_code, 400)
        self.assertEqual(self._accion(self.admin, 'reabrir').status_code, 400)
        self.assertEqual(self._accion(self.sup2, 'actuaciones', tipo='RESPUESTA', texto='Reparado otra vez').status_code, 201)
        self.assertEqual(self._accion(self.director, 'conformidad').status_code, 200)
        self.assertEqual(self._accion(self.creador, 'cerrar').status_code, 200)
        self.assertEqual(list(self.t1.actuaciones.filter(
            tipo=TipoActuacion.CONFORMIDAD,
        ).order_by('pk').values_list('ciclo', flat=True)), [1, 2])

    def test_reapertura_por_rol_director_y_atribucion_de_inspector(self):
        self.assertEqual(self._accion(self.sup2, 'actuaciones', tipo='RESPUESTA', texto='Reparado').status_code, 201)
        self.assertEqual(self._accion(self.admin, 'conformidad').status_code, 200)
        self.assertEqual(self._accion(self.admin, 'cerrar').status_code, 200)

        self.assertFalse(self.creador.puede_reabrir)
        self.assertEqual(self._accion(self.creador, 'reabrir').status_code, 403)
        self.creador.puede_reabrir = True
        self.creador.save()
        self.assertEqual(self._accion(self.creador, 'reabrir').status_code, 200)

        self.assertEqual(self._accion(self.sup2, 'actuaciones', tipo='RESPUESTA', texto='Reparado otra vez').status_code, 201)
        self.assertEqual(self._accion(self.admin, 'conformidad').status_code, 200)
        self.assertEqual(self._accion(self.admin, 'cerrar').status_code, 200)
        self.director.puede_reabrir = False
        self.director.save()
        self.assertEqual(self._accion(self.director, 'reabrir').status_code, 200)

    def test_solicitud_subsanacion_retira_conformidad_sin_cerrar(self):
        self.assertEqual(self._accion(self.sup2, 'actuaciones', tipo='RESPUESTA', texto='Reparado').status_code, 201)
        self.assertEqual(self._accion(self.creador, 'conformidad').status_code, 200)
        self.client.force_authenticate(self.creador)
        detalle = self.client.get(f'/api/tickets/{self.t1.codigo}/').data
        self.assertIn('SOLICITUD_SUBSANACION', detalle['acciones_permitidas'])
        self.assertIn('CIERRE', detalle['acciones_permitidas'])

        respuesta = self._accion(
            self.creador, 'actuaciones', tipo='SOLICITUD_SUBSANACION',
            texto='Falta un antecedente que no fue revisado.',
        )
        self.assertEqual(respuesta.status_code, 201)
        self.assertEqual(respuesta.data['estado_desde'], EstadoTicket.SUBSANADO_CONFORME)
        self.assertEqual(respuesta.data['estado_hasta'], EstadoTicket.REQUIERE_NUEVA_SUBSANACION)
        self.t1.refresh_from_db()
        self.assertEqual(self.t1.estado, EstadoTicket.REQUIERE_NUEVA_SUBSANACION)
        self.assertIsNone(self.t1.fecha_subsanado)
        self.assertIsNone(self.t1.fecha_cierre)
        self.assertTrue(self.t1.actuaciones.filter(tipo=TipoActuacion.CONFORMIDAD).exists())

    def test_conformidad_y_cierre_bloquean_nuevas_actuaciones(self):
        self.assertEqual(self._accion(self.sup2, 'actuaciones', tipo='RESPUESTA', texto='Reparado').status_code, 201)
        self.assertEqual(self._accion(self.admin, 'conformidad').status_code, 200)
        for estado in (EstadoTicket.SUBSANADO_CONFORME, EstadoTicket.CERRADO):
            with self.subTest(estado=estado):
                if estado == EstadoTicket.CERRADO:
                    self.assertEqual(self._accion(self.admin, 'cerrar').status_code, 200)
                for usuario, tipo in ((self.sup2, 'RESPUESTA'), (self.sup2, 'COMENTARIO'), (self.creador, 'COMENTARIO')):
                    respuesta = self._accion(usuario, 'actuaciones', tipo=tipo, texto='Nueva actuación')
                    self.assertEqual(respuesta.status_code, 400)
                self.t1.refresh_from_db()
                self.assertEqual(self.t1.estado, estado)
