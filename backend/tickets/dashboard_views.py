from datetime import timedelta
from django.db.models import Count, Min, Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema, OpenApiParameter, OpenApiTypes

from .models import Ticket, TicketActuacion, EstadoTicket, TipoActuacion
from .servicios import calcular_dias_restantes, hoy_en_chile
from .serializers import ActuacionRecienteSerializer
from .reportes import generar_pdf_listado_tickets, generar_pdf_timeline_ticket
from .acceso import obtener_ticket_visible, tickets_visibles, filtrar_por_supervisor_respuesta
from .validacion import fecha_query


class DashboardView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Métricas, distribución y resumen del dashboard",
        description="Retorna indicadores agregados, conteo por estados, serie temporal, tickets próximos a vencer y actividad reciente.",
        parameters=[
            OpenApiParameter('period', OpenApiTypes.STR, description='Periodo en días (30, 90, 365)'),
            OpenApiParameter('fecha_desde', OpenApiTypes.DATE, description='Fecha de creación desde (YYYY-MM-DD)'),
            OpenApiParameter('fecha_hasta', OpenApiTypes.DATE, description='Fecha de creación hasta (YYYY-MM-DD)'),
            OpenApiParameter('todo', OpenApiTypes.STR, description='1 para todo el periodo, sin ventana de 30 días'),
            OpenApiParameter('empresa', OpenApiTypes.STR, description='Filtro por RUT o nombre de empresa'),
            OpenApiParameter('contrato', OpenApiTypes.STR, description='Filtro por código o ID de contrato'),
            OpenApiParameter('area', OpenApiTypes.STR, description='Filtro por área municipal'),
            OpenApiParameter('estado', OpenApiTypes.STR, description='Filtro por estado'),
            OpenApiParameter('supervisor', OpenApiTypes.STR, description='ID de usuario, RUT o nombre del supervisor que respondió'),
        ],
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        user = request.user
        hoy = hoy_en_chile()

        # Periodo
        period_str = request.query_params.get('period', '30')
        dias_periodo = 30
        if period_str == '90':
            dias_periodo = 90
        elif period_str == '365':
            dias_periodo = 365

        fecha_limite = hoy - timedelta(days=dias_periodo)

        queryset = tickets_visibles(user).filter(es_borrador=False)

        # El periodo se mide por fecha de creación del ticket.
        fecha_desde = fecha_query(request.query_params.get('fecha_desde'), 'fecha_desde')
        fecha_hasta = fecha_query(request.query_params.get('fecha_hasta'), 'fecha_hasta')
        todo = request.query_params.get('todo') == '1'
        queryset_periodo = queryset
        if fecha_desde:
            queryset_periodo = queryset_periodo.filter(fecha_creacion__date__gte=fecha_desde)
        elif not todo:
            queryset_periodo = queryset_periodo.filter(fecha_creacion__date__gte=fecha_limite)
        if fecha_hasta:
            queryset_periodo = queryset_periodo.filter(fecha_creacion__date__lte=fecha_hasta)

        # Filtros adicionales
        empresa_param = request.query_params.get('empresa') or request.query_params.get('company_id')
        if empresa_param:
            queryset_periodo = queryset_periodo.filter(
                Q(empresa__rut__iexact=empresa_param)
                | Q(empresa__nombre__icontains=empresa_param)
                | Q(empresa_id=int(empresa_param) if empresa_param.isdigit() else -1)
            )

        contrato_param = request.query_params.get('contrato') or request.query_params.get('contract_id')
        if contrato_param:
            queryset_periodo = queryset_periodo.filter(
                Q(contrato__codigo__iexact=contrato_param)
                | Q(contrato__nombre__icontains=contrato_param)
                | Q(contrato_id=int(contrato_param) if contrato_param.isdigit() else -1)
            )

        area_param = request.query_params.get('area') or request.query_params.get('area_id')
        if area_param:
            queryset_periodo = queryset_periodo.filter(
                Q(area__nombre__icontains=area_param)
                | Q(area_id=int(area_param) if area_param.isdigit() else -1)
            )

        supervisor_param = request.query_params.get('supervisor')
        if supervisor_param:
            queryset_periodo = filtrar_por_supervisor_respuesta(queryset_periodo, supervisor_param)

        estado_param = request.query_params.get('estado') or request.query_params.get('status')
        if estado_param:
            queryset_periodo = queryset_periodo.filter(estado=estado_param.upper().strip())

        # Conteo por estado
        conteo_estados = {
            EstadoTicket.ABIERTO: 0,
            EstadoTicket.RESPONDIDO: 0,
            EstadoTicket.REQUIERE_NUEVA_SUBSANACION: 0,
            EstadoTicket.VENCIDO: 0,
            EstadoTicket.SUBSANADO_CONFORME: 0,
            EstadoTicket.CERRADO: 0,
        }

        counts = queryset_periodo.values('estado').annotate(total=Count('id'))
        for c in counts:
            if c['estado'] in conteo_estados:
                conteo_estados[c['estado']] = c['total']

        total_periodo = sum(conteo_estados.values())

        # Vencidos por fecha: siguen pendientes aunque la empresa ya haya respondido.
        estados_cerrados = (EstadoTicket.SUBSANADO_CONFORME, EstadoTicket.CERRADO)
        vencidos = (
            queryset_periodo.filter(fecha_vencimiento__lt=hoy)
            .exclude(estado__in=estados_cerrados)
            .count()
        )

        # Segmentos visuales compatibles con el componente de Frontend Next.js
        segmentos = [
            {"label": "Abiertos", "valor": conteo_estados[EstadoTicket.ABIERTO], "color": "bg-azul"},
            {"label": "Pendientes de revisión", "valor": conteo_estados[EstadoTicket.RESPONDIDO], "color": "bg-amarillo"},
            {"label": "Requiere nueva subsanación", "valor": conteo_estados[EstadoTicket.REQUIERE_NUEVA_SUBSANACION], "color": "bg-rojo-300"},
            {"label": "Vencidos sin respuesta", "valor": conteo_estados[EstadoTicket.VENCIDO], "color": "bg-rojo"},
            {"label": "Subsanados conforme", "valor": conteo_estados[EstadoTicket.SUBSANADO_CONFORME], "color": "bg-verde"},
            {"label": "Cerrados", "valor": conteo_estados[EstadoTicket.CERRADO], "color": "bg-ink-200"},
        ]

        # Próximos a vencer (o vencidos aún no cerrados)
        proximos_qs = (
            queryset_periodo.filter(
                estado__in=[
                    EstadoTicket.ABIERTO,
                    EstadoTicket.RESPONDIDO,
                    EstadoTicket.REQUIERE_NUEVA_SUBSANACION,
                    EstadoTicket.VENCIDO,
                ]
            )
            .select_related('empresa', 'prioridad')
            .order_by('fecha_vencimiento')[:8]
        )

        proximos_vencer = []
        for t in proximos_qs:
            dias_rest = calcular_dias_restantes(t.fecha_vencimiento, hoy)
            proximos_vencer.append({
                "id": t.id,
                "codigo": t.codigo,
                "empresa": t.empresa.nombre,
                "prioridad": t.prioridad.nombre.upper().replace(' ', '_'),
                "fecha_vencimiento": t.fecha_vencimiento.strftime('%Y-%m-%d'),
                "dias_restantes": dias_rest,
                "estado": t.estado,
            })

        # Actividad reciente
        act_qs = TicketActuacion.objects.select_related(
            'ticket', 'usuario', 'ticket__empresa'
        ).order_by('-created_at')
        act_qs = act_qs.filter(ticket__in=queryset_periodo)
        act_qs = act_qs[:5]

        actividad_data = ActuacionRecienteSerializer(act_qs, many=True, context={'request': request}).data

        # Métricas de tiempo de respuesta y cierre (ResumenDTO)
        cerrados = queryset_periodo.filter(fecha_cierre__isnull=False)
        dias_cierre = [(t.fecha_cierre.date() - t.fecha_creacion.date()).days for t in cerrados if t.fecha_cierre and t.fecha_creacion]
        promedio_cierre = round(sum(dias_cierre) / len(dias_cierre), 1) if dias_cierre else None

        respondidos_qs = queryset_periodo.annotate(
            primera_respuesta=Min(
                'actuaciones__created_at',
                filter=Q(actuaciones__tipo=TipoActuacion.RESPUESTA_EMPRESA),
            )
        ).filter(primera_respuesta__isnull=False)
        respuestas = list(respondidos_qs.values_list('fecha_creacion', 'primera_respuesta'))
        dias_resp = [(primera.date() - creado.date()).days for creado, primera in respuestas]
        promedio_resp = round(sum(dias_resp) / len(dias_resp), 1) if dias_resp else None
        respondidos_count = len(respuestas)

        return Response({
            "total": total_periodo,
            "periodo_dias": dias_periodo,
            "por_estado": conteo_estados,
            "vencidos": vencidos,
            "respondidos": respondidos_count,
            "tiempo_respuesta": {
                "promedio_dias": promedio_resp,
                "muestra": len(dias_resp),
            },
            "tiempo_cierre": {
                "promedio_dias": promedio_cierre,
                "muestra": len(dias_cierre),
            },
            "segmentos": segmentos,
            "proximos_vencer": proximos_vencer,
            "actividad_reciente": actividad_data,
        })


class ReporteTicketsPDFView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Descargar informe general de tickets en PDF",
        description="Genera un reporte PDF consolidado con los tickets filtrados.",
        responses={(200, 'application/pdf'): OpenApiTypes.BINARY},
    )
    def get(self, request):
        user = request.user
        queryset = (
            Ticket.objects.select_related('empresa', 'area', 'prioridad', 'creado_por', 'responsable')
            .filter(es_borrador=False)
            .order_by('-fecha_creacion')
        )

        queryset = tickets_visibles(user, queryset)

        filtros_desc = []
        empresa_param = request.query_params.get('empresa')
        if empresa_param:
            queryset = queryset.filter(Q(empresa__rut__iexact=empresa_param) | Q(empresa__nombre__icontains=empresa_param))
            filtros_desc.append(f"Empresa: {empresa_param}")

        area_param = request.query_params.get('area')
        if area_param:
            queryset = queryset.filter(area__nombre__icontains=area_param)
            filtros_desc.append(f"Área: {area_param}")

        estado_param = request.query_params.get('estado')
        if estado_param:
            queryset = queryset.filter(estado=estado_param.upper().strip())
            filtros_desc.append(f"Estado: {estado_param}")

        fecha_desde = fecha_query(request.query_params.get('fecha_desde'), 'fecha_desde')
        if fecha_desde:
            queryset = queryset.filter(fecha_creacion__date__gte=fecha_desde)
            filtros_desc.append(f"Desde: {fecha_desde.isoformat()}")

        fecha_hasta = fecha_query(request.query_params.get('fecha_hasta'), 'fecha_hasta')
        if fecha_hasta:
            queryset = queryset.filter(fecha_creacion__date__lte=fecha_hasta)
            filtros_desc.append(f"Hasta: {fecha_hasta.isoformat()}")

        supervisor = request.query_params.get('supervisor') or request.query_params.get('supervisor_id')
        queryset = filtrar_por_supervisor_respuesta(queryset, supervisor)
        if supervisor:
            if supervisor.isdigit():
                autor = TicketActuacion.objects.filter(
                    ticket__in=queryset, tipo='respuesta_empresa', usuario_id=int(supervisor),
                ).values_list('usuario__nombre', flat=True).first() or 'Sin coincidencias'
            else:
                autor = supervisor
            filtros_desc.append(f"Supervisor que respondió: {autor}")

        pdf_bytes = generar_pdf_listado_tickets(
            tickets_qs=queryset,
            usuario_solicitante=user,
            filtros_texto=", ".join(filtros_desc) if filtros_desc else "Sin filtros específicos",
        )

        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        filename = f"reporte_tickets_{timezone.localdate().strftime('%Y%m%d')}.pdf"
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response


class TicketTimelinePDFView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Descargar expediente y bitácora de un ticket en PDF",
        description="Genera la ficha formal con el historial inmutable de actuaciones del ticket.",
        responses={(200, 'application/pdf'): OpenApiTypes.BINARY},
    )
    def get(self, request, codigo):
        user = request.user
        ticket = obtener_ticket_visible(user, codigo)

        pdf_bytes = generar_pdf_timeline_ticket(ticket, usuario_solicitante=user)

        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="ticket_{ticket.codigo}_bitacora.pdf"'
        return response
