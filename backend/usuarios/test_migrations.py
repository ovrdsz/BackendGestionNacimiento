from django.contrib.auth.hashers import make_password
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class UsuarioAreaMigrationTests(TransactionTestCase):
    def test_migracion_conserva_cuentas_sin_asignar_areas(self):
        anterior = [('usuarios', '0001_initial')]
        nueva = [('usuarios', '0002_usuario_area')]
        executor = MigrationExecutor(connection)
        destino = executor.loader.graph.leaf_nodes()
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(destino))
        executor.migrate(anterior)
        UsuarioAnterior = executor.loader.project_state(anterior).apps.get_model('usuarios', 'Usuario')
        password = make_password('Password123!')
        usuario = UsuarioAnterior.objects.create(
            email='cuenta-existente@test.cl', nombre='Cuenta existente',
            rol='director', password=password,
        )

        executor = MigrationExecutor(connection)
        executor.migrate(nueva)
        UsuarioNuevo = executor.loader.project_state(nueva).apps.get_model('usuarios', 'Usuario')
        migrado = UsuarioNuevo.objects.get(pk=usuario.pk)
        self.assertEqual(migrado.email, usuario.email)
        self.assertEqual(migrado.password, password)
        self.assertEqual(migrado.rol, 'director')
        self.assertIsNone(migrado.area_id)
