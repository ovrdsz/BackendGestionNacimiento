from datetime import date

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class EquipoContratoMigrationTests(TransactionTestCase):
    def test_retirar_supervisor_del_contrato_conserva_ticket_y_autor(self):
        executor = MigrationExecutor(connection)
        destino = executor.loader.graph.leaf_nodes()
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(destino))
        anterior = [
            ('contratos', '0004_alter_contrato_dias_respuesta_ticket'),
            ('tickets', '0004_alter_ticket_supervisor'),
            ('usuarios', '0004_alter_usuario_area'),
        ]
        executor.migrate(anterior)
        apps = executor.loader.project_state(anterior).apps
        usuario = apps.get_model('usuarios', 'Usuario').objects.create(email='historico@test.cl', nombre='Autor histórico', rol='supervisor_empresa')
        empresa = apps.get_model('contratos', 'Empresa').objects.create(rut='76111111-1', nombre='Empresa histórica')
        supervisor = apps.get_model('contratos', 'Supervisor').objects.create(usuario=usuario, empresa=empresa)
        contrato = apps.get_model('contratos', 'Contrato').objects.create(
            codigo='CT-HISTORICO', nombre='Contrato histórico', empresa=empresa, supervisor=supervisor,
            fecha_inicio=date(2026, 1, 1), fecha_termino=date(2026, 12, 31),
        )
        area = apps.get_model('configuracion', 'Area').objects.create(nombre='Unidad histórica')
        prioridad = apps.get_model('configuracion', 'Prioridad').objects.create(nombre='Normal', dias_habiles=5)
        ticket = apps.get_model('tickets', 'Ticket').objects.create(
            codigo='FIS-HISTORICO', numero=1, anio=2026, empresa=empresa, contrato=contrato,
            supervisor=supervisor, creado_por=usuario, area=area, prioridad=prioridad,
            fecha_observacion=date(2026, 1, 5), fecha_vencimiento=date(2026, 1, 12), plazo_dias_habiles=5,
        )
        actuacion = apps.get_model('tickets', 'TicketActuacion').objects.create(
            ticket=ticket, usuario=usuario, tipo='respuesta_empresa', contenido='Respuesta histórica',
        )
        executor = MigrationExecutor(connection)
        executor.migrate(destino)
        apps = executor.loader.project_state(destino).apps
        conservado = apps.get_model('tickets', 'Ticket').objects.get(pk=ticket.pk)
        self.assertEqual(conservado.contrato_id, contrato.pk)
        self.assertEqual(conservado.supervisor_id, supervisor.pk)
        self.assertEqual(apps.get_model('tickets', 'TicketActuacion').objects.get(pk=actuacion.pk).usuario_id, usuario.pk)
