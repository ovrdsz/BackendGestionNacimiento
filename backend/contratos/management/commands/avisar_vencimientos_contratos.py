from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from configuracion.servicios import (
    dias_anticipacion_contrato,
    frecuencia_avisos_contrato_dias,
    repetir_avisos_contrato,
)
from contratos.models import Contrato
from contratos.notificaciones import notificar_contrato
from tickets.models import Notificacion, TipoActuacion


class Command(BaseCommand):
    help = "Avisa los contratos próximos a vencer y los ya vencidos."

    def handle(self, *args, **options):
        hoy = timezone.localdate()
        anticipacion = dias_anticipacion_contrato()
        repetir = repetir_avisos_contrato()
        frecuencia = frecuencia_avisos_contrato_dias()

        contratos = Contrato.objects.filter(
            activo=True,
            fecha_inicio__lte=hoy,
            fecha_termino__lte=hoy + timedelta(days=anticipacion),
        ).select_related('empresa')

        emitidos = 0
        for contrato in contratos:
            dias_restantes = (contrato.fecha_termino - hoy).days
            if dias_restantes < 0:
                notificar_contrato(
                    contrato=contrato,
                    tipo=TipoActuacion.VENCIMIENTO_CONTRATO,
                    texto=(
                        f"El contrato {contrato.codigo} ({contrato.nombre}) venció el "
                        f"{contrato.fecha_termino.strftime('%d-%m-%Y')} sin renovación registrada."
                    ),
                    clave_evento=f"vencido:{contrato.fecha_termino.isoformat()}",
                )
                emitidos += 1
                continue

            clave_serie = f"recordatorio:{contrato.fecha_termino.isoformat()}:"
            ultimo = Notificacion.objects.filter(
                contrato=contrato,
                clave_evento__startswith=clave_serie,
            ).order_by('-created_at').first()

            debe_avisar = ultimo is None
            if ultimo is not None and repetir:
                ultima_fecha = timezone.localtime(ultimo.created_at).date()
                debe_avisar = (hoy - ultima_fecha).days >= frecuencia

            if not debe_avisar:
                continue

            notificar_contrato(
                contrato=contrato,
                tipo=TipoActuacion.POR_VENCER_CONTRATO,
                texto=(
                    f"El contrato {contrato.codigo} ({contrato.nombre}) vence el "
                    f"{contrato.fecha_termino.strftime('%d-%m-%Y')}. "
                    f"Quedan {dias_restantes} días."
                ),
                clave_evento=f"{clave_serie}{hoy.isoformat()}",
            )
            emitidos += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Avisos de contratos procesados: {emitidos} de {contratos.count()} contratos."
            )
        )
