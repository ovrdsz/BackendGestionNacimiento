import shutil
from pathlib import Path

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand
from django.db import transaction

from configuracion.models import DestinatarioNotificacion
from contratos.models import Contrato, Empresa, OrdenCompra, Supervisor
from auditoria.models import RegistroAuditoria
from tickets.models import BorradorTicket, Ticket
from usuarios.models import RolUsuario, Usuario


class Command(BaseCommand):
    help = "Elimina todos los datos agregables y deja solo catálogos + usuario admin."

    def add_arguments(self, parser):
        parser.add_argument(
            "--noinput",
            action="store_true",
            help="No solicitar confirmación antes de borrar.",
        )

    def handle(self, *args, **options):
        if not options["noinput"]:
            respuesta = input(
                "Esto borrará todos los tickets, contratos, empresas y usuarios "
                "(salvo el admin). ¿Continuar? [s/N]: "
            )
            if respuesta.lower() not in ("s", "si", "sí"):
                self.stdout.write(self.style.WARNING("Operación cancelada."))
                return

        with transaction.atomic():
            self.stdout.write("Borrando tickets y datos relacionados...")
            Ticket.objects.all().delete()
            BorradorTicket.objects.all().delete()
            # Los modelos FotoBorrador y AdjuntoBorrador se borran en cascada
            # con BorradorTicket; las notificaciones, actuaciones, adjuntos,
            # participantes y enlaces se borran en cascada con Ticket.

            self.stdout.write("Borrando contratos, empresas y supervisores...")
            OrdenCompra.objects.all().delete()
            Contrato.objects.all().delete()
            Supervisor.objects.all().delete()
            Empresa.objects.all().delete()

            self.stdout.write("Borrando destinatarios de notificación...")
            DestinatarioNotificacion.objects.all().delete()

            self.stdout.write("Borrando registros de auditoría...")
            RegistroAuditoria.objects.all().delete()

            self.stdout.write("Borrando usuarios...")
            Usuario.objects.all().delete()

            self.stdout.write("Recreando usuario administrador...")
            Usuario.objects.create_superuser(
                email="admin@nacimiento.cl",
                password="admin1234",
                nombre="Administrador General",
                rut="11.111.111-1",
                rol=RolUsuario.ADMINISTRADOR,
                puede_dar_conformidad=True,
                puede_reabrir=True,
            )

            self.stdout.write("Cerrando sesiones activas...")
            Session.objects.all().delete()

        self.stdout.write("Limpiando archivos multimedia...")
        self._limpiar_media()

        self.stdout.write(
            self.style.SUCCESS(
                "Base de datos vaciada. Solo quedan catálogos y el usuario admin."
            )
        )

    def _limpiar_media(self):
        media_root = Path(settings.MEDIA_ROOT)
        for subdir in ("adjuntos_tickets", "borradores"):
            path = media_root / subdir
            if path.exists():
                shutil.rmtree(path)
                self.stdout.write(f"  - Eliminado {path}")
