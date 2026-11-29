from datetime import timedelta

from django.core import mail
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from configuracion.models import Area, ParametroSistema, Prioridad
from tickets.models import Notificacion, Ticket, TicketParticipante, TipoActuacion
from usuarios.models import RolUsuario, Usuario

from .models import Contrato, Empresa, Supervisor
from .notificaciones import notificar_contrato


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class NotificacionesContratoTestCase(APITestCase):
    def setUp(self):
        hoy = timezone.localdate()
        self.area = Area.objects.create(nombre='Obras Municipales')
        self.prioridad = Prioridad.objects.create(nombre='Normal', dias_habiles=5)
        self.empresa = Empresa.objects.create(rut='76123456-7', nombre='Constructora Test SpA')
        self.otra_empresa = Empresa.objects.create(rut='77987654-3', nombre='Otra Empresa SpA')

        self.admin = self.crear_usuario('admin@test.cl', 'Admin', RolUsuario.ADMINISTRADOR)
        self.director = self.crear_usuario('director@test.cl', 'Directora', RolUsuario.DIRECTOR)
        self.participante = self.crear_usuario('participante@test.cl', 'Participante', RolUsuario.USUARIO_MUNICIPAL)
        self.ajeno = self.crear_usuario('ajeno@test.cl', 'Ajeno', RolUsuario.USUARIO_MUNICIPAL)
        self.sup_usuario = self.crear_usuario('sup@test.cl', 'Supervisor', RolUsuario.SUPERVISOR_EMPRESA)
        self.sup_inactivo = self.crear_usuario('sup-inactivo@test.cl', 'Sup Inactivo', RolUsuario.SUPERVISOR_EMPRESA)
        self.sup_otra = self.crear_usuario('otra@test.cl', 'Sup Otra', RolUsuario.SUPERVISOR_EMPRESA)

        self.supervisor = Supervisor.objects.create(
            usuario=self.sup_usuario, empresa=self.empresa, activo=True,
        )
        Supervisor.objects.create(usuario=self.sup_inactivo, empresa=self.empresa, activo=False)
        Supervisor.objects.create(usuario=self.sup_otra, empresa=self.otra_empresa, activo=True)

        self.contrato = Contrato.objects.create(
            codigo='CT-2026-001',
            nombre='Mantención de vías',
            empresa=self.empresa,
            fecha_inicio=hoy - timedelta(days=10),
            fecha_termino=hoy + timedelta(days=20),
        )
        self.ticket = Ticket.objects.create(
            codigo='FIS-2026-0001',
            numero=1,
            anio=hoy.year,
            empresa=self.empresa,
            area=self.area,
            contrato=self.contrato,
            prioridad=self.prioridad,
            creado_por=self.participante,
            descripcion='Observación de prueba',
            plazo_dias_habiles=5,
            fecha_vencimiento=hoy + timedelta(days=5),
        )
        TicketParticipante.objects.create(
            ticket=self.ticket, usuario=self.participante, rol='creador',
        )

        self.client.force_authenticate(user=self.admin)

    def crear_usuario(self, email, nombre, rol):
        return Usuario.objects.create_user(
            email=email,
            password='pass',
            nombre=nombre,
            rol=rol,
            area=self.area if rol in (RolUsuario.DIRECTOR, RolUsuario.USUARIO_MUNICIPAL) else None,
        )

    def configurar_avisos(self, anticipacion=10, repetir=True, frecuencia=5):
        ParametroSistema.objects.update_or_create(
            clave='DIAS_ANTICIPACION_CONTRATO', defaults={'valor': str(anticipacion)},
        )
        ParametroSistema.objects.update_or_create(
            clave='REPETIR_AVISOS_CONTRATO', defaults={'valor': str(repetir)},
        )
        ParametroSistema.objects.update_or_create(
            clave='FRECUENCIA_AVISOS_CONTRATO_DIAS', defaults={'valor': str(frecuencia)},
        )

    def test_actualizacion_avisa_solo_a_los_involucrados(self):
        respuesta = self.client.patch(
            f'/api/contratos/{self.contrato.codigo}/',
            {'fecha_termino': (timezone.localdate() + timedelta(days=30)).isoformat()},
            format='json',
        )

        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        destinatarios = set(
            Notificacion.objects.filter(
                contrato=self.contrato,
                tipo=TipoActuacion.ACTUALIZACION_CONTRATO,
            ).values_list('usuario_id', flat=True)
        )
        self.assertEqual(
            destinatarios,
            {self.admin.pk, self.director.pk, self.participante.pk, self.sup_usuario.pk},
        )
        self.assertFalse(Notificacion.objects.filter(usuario=self.ajeno).exists())
        self.assertFalse(Notificacion.objects.filter(usuario=self.sup_inactivo).exists())
        self.assertFalse(Notificacion.objects.filter(usuario=self.sup_otra).exists())

    def test_aviso_de_contrato_envia_correo_a_los_mismos_destinatarios_sin_duplicar(self):
        with self.captureOnCommitCallbacks(execute=True):
            notificar_contrato(
                self.contrato, TipoActuacion.POR_VENCER_CONTRATO, 'El contrato vence pronto.', 'prueba:correo',
            )

        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(
            mail.outbox[0].subject,
            '[CT-2026-001] Contrato por vencer - Municipalidad de Nacimiento',
        )
        self.assertEqual(
            set(mail.outbox[0].bcc),
            {self.admin.email, self.director.email, self.participante.email, self.sup_usuario.email},
        )

        with self.captureOnCommitCallbacks(execute=True):
            notificar_contrato(
                self.contrato, TipoActuacion.POR_VENCER_CONTRATO, 'El contrato vence pronto.', 'prueba:correo',
            )
        self.assertEqual(len(mail.outbox), 1)

    def test_comando_avisa_por_vencer_y_repite_sin_duplicar(self):
        self.configurar_avisos()
        contrato = Contrato.objects.create(
            codigo='CT-2026-002',
            nombre='Contrato por vencer',
            empresa=self.empresa,
            fecha_inicio=timezone.localdate() - timedelta(days=5),
            fecha_termino=timezone.localdate() + timedelta(days=5),
        )

        call_command('avisar_vencimientos_contratos')
        primeros = Notificacion.objects.filter(contrato=contrato)
        self.assertEqual(primeros.count(), 3)
        self.assertTrue(primeros.filter(tipo=TipoActuacion.POR_VENCER_CONTRATO).exists())

        call_command('avisar_vencimientos_contratos')
        self.assertEqual(Notificacion.objects.filter(contrato=contrato).count(), 3)

        primeros.update(
            created_at=timezone.now() - timedelta(days=6),
            clave_evento=(
                f"recordatorio:{contrato.fecha_termino.isoformat()}:"
                f"{(timezone.localdate() - timedelta(days=6)).isoformat()}"
            ),
        )
        call_command('avisar_vencimientos_contratos')
        self.assertEqual(Notificacion.objects.filter(contrato=contrato).count(), 6)

    def test_comando_avisa_contrato_vencido_una_sola_vez(self):
        self.configurar_avisos()
        contrato = Contrato.objects.create(
            codigo='CT-2026-003',
            nombre='Contrato vencido',
            empresa=self.empresa,
            fecha_inicio=timezone.localdate() - timedelta(days=20),
            fecha_termino=timezone.localdate() - timedelta(days=1),
        )

        call_command('avisar_vencimientos_contratos')
        call_command('avisar_vencimientos_contratos')

        avisos = Notificacion.objects.filter(
            contrato=contrato, tipo=TipoActuacion.VENCIMIENTO_CONTRATO,
        )
        self.assertEqual(avisos.count(), 3)
        self.assertEqual(avisos.values('usuario_id').distinct().count(), 3)

    def test_notificacion_de_contrato_respeta_alcance_del_supervisor(self):
        Notificacion.objects.create(
            usuario=self.sup_otra,
            contrato=self.contrato,
            tipo=TipoActuacion.POR_VENCER_CONTRATO,
            texto='Aviso de otra empresa',
            clave_evento='prueba:alcance',
        )
        self.client.force_authenticate(user=self.sup_otra)

        respuesta = self.client.get('/api/notificaciones/?page_size=10')

        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        self.assertEqual(respuesta.data['count'], 0)

    def test_configuracion_de_avisos_se_guarda_y_valida(self):
        respuesta = self.client.patch(
            '/api/configuracion/',
            {
                'dias_anticipacion_contrato': 15,
                'repetir_avisos_contrato': True,
                'frecuencia_avisos_contrato_dias': 2,
            },
            format='json',
        )

        self.assertEqual(respuesta.status_code, status.HTTP_200_OK)
        self.assertEqual(respuesta.data['dias_anticipacion_contrato'], 15)
        self.assertTrue(respuesta.data['repetir_avisos_contrato'])
        self.assertEqual(respuesta.data['frecuencia_avisos_contrato_dias'], 2)

        invalida = self.client.patch(
            '/api/configuracion/',
            {'dias_anticipacion_contrato': 0},
            format='json',
        )
        self.assertEqual(invalida.status_code, status.HTTP_400_BAD_REQUEST)
