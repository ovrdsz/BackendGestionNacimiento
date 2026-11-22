from django.core.management.base import BaseCommand
from django.db import transaction

from tickets.models import Ticket, TicketActuacion, EstadoTicket, TipoActuacion
from tickets.servicios import hoy_en_chile, notificar_evento_servicio


class Command(BaseCommand):
    help = "Revisa los tickets activos cuya fecha de vencimiento haya expirado y los transiciona a estado VENCIDO"

    def handle(self, *args, **options):
        hoy = hoy_en_chile()
        self.stdout.write(f"Iniciando revisión de vencimientos al día {hoy}...")

        # Tickets que han superado el plazo (el día de vencimiento aún cuenta como vigente)
        estados_vencibles = (EstadoTicket.ABIERTO, EstadoTicket.REQUIERE_NUEVA_SUBSANACION)
        tickets_por_vencer = Ticket.objects.filter(
            estado__in=estados_vencibles,
            fecha_vencimiento__lt=hoy,
            es_borrador=False,
        )
        candidatos = list(tickets_por_vencer.values_list('pk', flat=True))

        total = len(candidatos)
        if total == 0:
            self.stdout.write(self.style.SUCCESS("No existen tickets vencidos pendientes de actualización."))
            return

        procesados = 0
        for ticket_id in candidatos:
            with transaction.atomic():
                ticket = Ticket.objects.select_for_update().filter(
                    pk=ticket_id, estado__in=estados_vencibles,
                    fecha_vencimiento__lt=hoy, es_borrador=False,
                ).first()
                if ticket is None:
                    continue
                estado_anterior = ticket.estado
                ticket.estado = EstadoTicket.VENCIDO
                ticket.save(update_fields=['estado', 'updated_at'])

                # Registrar actuación inmutable de vencimiento
                ultimo_ciclo = (
                    ticket.actuaciones.order_by('-ciclo')
                    .values_list('ciclo', flat=True)
                    .first()
                ) or 1

                TicketActuacion.objects.create(
                    ticket=ticket,
                    usuario=None,  # Automático por el sistema
                    tipo=TipoActuacion.VENCIMIENTO,
                    ciclo=ultimo_ciclo,
                    contenido=f"Plazo legal de respuesta ({ticket.plazo_dias_habiles} días hábiles) expirado el {ticket.fecha_vencimiento.strftime('%d-%m-%Y')}.",
                    estado_anterior=estado_anterior,
                    estado_nuevo=EstadoTicket.VENCIDO,
                )

                # Notificar a los involucrados
                notificar_evento_servicio(
                    ticket=ticket,
                    tipo=TipoActuacion.VENCIMIENTO,
                    texto=f"El ticket {ticket.codigo} ha superado su plazo de vencimiento ({ticket.fecha_vencimiento.strftime('%d-%m-%Y')}) sin resolución.",
                    actor=None,
                )

                procesados += 1
                self.stdout.write(f"  - Ticket {ticket.codigo} transicionado a VENCIDO.")

        self.stdout.write(self.style.SUCCESS(f"Revisión completada exitosamente. Total procesados: {procesados}/{total}."))

