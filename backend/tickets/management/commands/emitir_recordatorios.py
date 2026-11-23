from django.core.management.base import BaseCommand
from django.utils import timezone

from configuracion.servicios import (
    dias_anticipacion_ticket,
    frecuencia_avisos_ticket_dias,
    repetir_avisos_ticket,
)
from tickets.models import Ticket, TicketActuacion, EstadoTicket, TipoActuacion
from tickets.servicios import hoy_en_chile, calcular_dias_restantes, notificar_evento_servicio


class Command(BaseCommand):
    help = "Emite recordatorios periódicos automáticos para tickets con vencimiento próximo o vencidos"

    def handle(self, *args, **options):
        hoy = hoy_en_chile()
        anticipacion = dias_anticipacion_ticket()
        repetir = repetir_avisos_ticket()
        frecuencia = frecuencia_avisos_ticket_dias()
        self.stdout.write(f"Iniciando emisión de recordatorios al día {hoy}...")

        # Tickets pendientes de resolución
        tickets_activos = Ticket.objects.filter(
            estado__in=[
                EstadoTicket.ABIERTO,
                EstadoTicket.REQUIERE_NUEVA_SUBSANACION,
                EstadoTicket.VENCIDO,
            ],
            es_borrador=False,
        ).select_related('empresa', 'supervisor', 'area')

        total = 0
        for ticket in tickets_activos:
            dias_restantes = calcular_dias_restantes(ticket.fecha_vencimiento, hoy)
            if dias_restantes > anticipacion:
                continue

            ultimo_recordatorio = (
                ticket.actuaciones.filter(tipo=TipoActuacion.RECORDATORIO)
                .order_by('-created_at')
                .values_list('created_at', flat=True)
                .first()
            )
            if ultimo_recordatorio is not None:
                if not repetir:
                    continue
                dias_desde_ultimo = (
                    hoy - timezone.localtime(ultimo_recordatorio).date()
                ).days
                if dias_desde_ultimo < frecuencia:
                    continue

            if dias_restantes == 0:
                mensaje_recordatorio = f"Recordatorio: El ticket {ticket.codigo} vence el día de hoy ({ticket.fecha_vencimiento.strftime('%d-%m-%Y')})."
            elif dias_restantes < 0:
                mensaje_recordatorio = f"Recordatorio de mora: El ticket {ticket.codigo} se encuentra vencido desde hace {abs(dias_restantes)} días hábiles."
            else:
                mensaje_recordatorio = f"Recordatorio preventivo: Restan {dias_restantes} días hábiles para el vencimiento del ticket {ticket.codigo} ({ticket.fecha_vencimiento.strftime('%d-%m-%Y')})."

            ultimo_ciclo = (
                ticket.actuaciones.order_by('-ciclo')
                .values_list('ciclo', flat=True)
                .first()
            ) or 1

            TicketActuacion.objects.create(
                ticket=ticket,
                usuario=None,
                tipo=TipoActuacion.RECORDATORIO,
                ciclo=ultimo_ciclo,
                contenido=mensaje_recordatorio,
                estado_anterior=ticket.estado,
                estado_nuevo=ticket.estado,
            )

            notificar_evento_servicio(
                ticket=ticket,
                tipo=TipoActuacion.RECORDATORIO,
                texto=mensaje_recordatorio,
                actor=None,
            )

            total += 1
            self.stdout.write(f"  - Recordatorio emitido para {ticket.codigo} (días restantes: {dias_restantes}).")

        self.stdout.write(self.style.SUCCESS(f"Emisión de recordatorios finalizada. Total emitidos: {total}."))

