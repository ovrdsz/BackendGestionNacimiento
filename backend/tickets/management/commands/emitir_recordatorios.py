from datetime import timedelta
from django.core.management.base import BaseCommand
from django.utils import timezone

from configuracion.models import ParametroSistema
from tickets.models import Ticket, TicketActuacion, EstadoTicket, TipoActuacion
from tickets.servicios import hoy_en_chile, calcular_dias_restantes, notificar_evento_servicio


class Command(BaseCommand):
    help = "Emite recordatorios periódicos automáticos para tickets con vencimiento próximo o vencidos"

    def handle(self, *args, **options):
        hoy = hoy_en_chile()
        self.stdout.write(f"Iniciando emisión de recordatorios al día {hoy}...")

        param = ParametroSistema.objects.filter(clave="FRECUENCIA_RECORDATORIO_DIAS").first()
        frecuencia_dias = int(param.valor) if param and param.valor.isdigit() else 1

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

            # Casos que ameritan recordatorio: faltan 1 o 2 días, o vence hoy, o está vencido
            debe_recordar = False
            mensaje_recordatorio = ""

            if dias_restantes == 0:
                debe_recordar = True
                mensaje_recordatorio = f"Recordatorio: El ticket {ticket.codigo} vence el día de hoy ({ticket.fecha_vencimiento.strftime('%d-%m-%Y')})."
            elif dias_restantes in [1, 2]:
                debe_recordar = True
                mensaje_recordatorio = f"Recordatorio preventivo: Restan {dias_restantes} días hábiles para el vencimiento del ticket {ticket.codigo} ({ticket.fecha_vencimiento.strftime('%d-%m-%Y')})."
            elif dias_restantes < 0:
                debe_recordar = True
                mensaje_recordatorio = f"Recordatorio de mora: El ticket {ticket.codigo} se encuentra vencido desde hace {abs(dias_restantes)} días hábiles."

            if debe_recordar:
                # Evitar duplicar recordatorio el mismo día
                ultimo_recordatorio_hoy = TicketActuacion.objects.filter(
                    ticket=ticket,
                    tipo=TipoActuacion.RECORDATORIO,
                    created_at__date=timezone.localdate(),
                ).exists()

                if not ultimo_recordatorio_hoy:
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

