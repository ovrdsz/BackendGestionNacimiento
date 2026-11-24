from django.core.management.base import BaseCommand
from django.db import transaction

from auditoria.models import RegistroAuditoria


class Command(BaseCommand):
    help = "Elimina todos los registros de auditoría."

    def add_arguments(self, parser):
        parser.add_argument(
            "--noinput",
            action="store_true",
            help="No solicitar confirmación antes de borrar.",
        )

    def handle(self, *args, **options):
        total = RegistroAuditoria.objects.count()
        if total == 0:
            self.stdout.write(
                self.style.WARNING("No hay registros de auditoría para borrar.")
            )
            return

        if not options["noinput"]:
            respuesta = input(
                f"Esto borrará {total} registros de auditoría de forma permanente. "
                "¿Continuar? [s/N]: "
            )
            if respuesta.lower() not in ("s", "si", "sí"):
                self.stdout.write(self.style.WARNING("Operación cancelada."))
                return

        with transaction.atomic():
            RegistroAuditoria.objects.all().delete()

        self.stdout.write(
            self.style.SUCCESS(
                f"Registros de auditoría eliminados: {total}."
            )
        )
