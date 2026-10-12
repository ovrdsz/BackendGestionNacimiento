from datetime import timedelta
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema, OpenApiParameter, OpenApiTypes

from usuarios.models import RolUsuario
from .models import Ticket, TicketActuacion, EstadoTicket
from .servicios import calcular_dias_restantes, hoy_en_chile
from .serializers import ActuacionRecienteSerializer
from .reportes import generar_pdf_listado_tickets, generar_pdf_timeline_ticket


class DashboardView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Métricas, distribución y resumen del dashboard",
        description="Retorna indicadores agregados, conteo por estados, serie temporal, tickets próximos a vencer y actividad reciente.",
        parameters=[
            OpenApiParameter('period', OpenApiTypes.STR, description='Periodo en días (30, 90, 365)'),
            OpenApiParameter('empresa', OpenApiTypes.STR, description='Filtro por RUT o nombre de empresa'),
            OpenApiParameter('area', OpenApiTypes.STR, description='Filtro por área municipal'),
            OpenApiParameter('estado', OpenApiTypes.STR, description='Filtro por estado'),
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

        queryset = Ticket.objects.filter(es_borrador=False)

        # Regla por rol
        if user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            if user.empresa_asignada:
                queryset = queryset.filter(empresa=user.empresa_asignada)
            else:
                queryset = queryset.none()

        # Filtro de periodo
        queryset_periodo = queryset.filter(fecha_creacion__date__gte=fecha_limite)

        # Filtros adicionales
        empresa_param = request.query_params.get('empresa') or request.query_params.get('company_id')
        if empresa_param:
            queryset_periodo = queryset_periodo.filter(
                Q(empresa__rut__iexact=empresa_param)
                | Q(empresa__nombre__icontains=empresa_param)
                | Q(empresa_id=int(empresa_param) if empresa_param.isdigit() else -1)
            )

        area_param = request.query_params.get('area') or request.query_params.get('area_id')
        if area_param:
            queryset_periodo = queryset_periodo.filter(
                Q(area__nombre__icontains=area_param)
                | Q(area_id=int(area_param) if area_param.isdigit() else -1)
            )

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

        # Segmentos visuales compatibles con el componente de Frontend Next.js
        segmentos = [
            {"label": "Abiertos", "valor": conteo_estados[EstadoTicket.ABIERTO], "color": "bg-azul"},
            {"label": "Respondidos", "valor": conteo_estados[EstadoTicket.RESPONDIDO], "color": "bg-amarillo"},
            {"label": "Requiere nueva subsanación", "valor": conteo_estados[EstadoTicket.REQUIERE_NUEVA_SUBSANACION], "color": "bg-rojo-300"},
            {"label": "Vencidos", "valor": conteo_estados[EstadoTicket.VENCIDO], "color": "bg-rojo"},
            {"label": "Subsanados conforme", "valor": conteo_estados[EstadoTicket.SUBSANADO_CONFORME], "color": "bg-verde"},
            {"label": "Cerrados", "valor": conteo_estados[EstadoTicket.CERRADO], "color": "bg-ink-200"},
        ]

        # Próximos a vencer (o vencidos aún no cerrados)
        proximos_qs = (
            queryset.filter(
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
        act_qs = (
            TicketActuacion.objects.select_related('ticket', 'usuario', 'ticket__empresa')
            .order_by('-created_at')[:5]
        )
        if user.rol == RolUsuario.SUPERVISOR_EMPRESA and user.empresa_asignada:
            act_qs = act_qs.filter(ticket__empresa=user.empresa_asignada)

        actividad_data = ActuacionRecienteSerializer(act_qs, many=True, context={'request': request}).data

        return Response({
            "total": total_periodo,
            "periodo_dias": dias_periodo,
            "por_estado": conteo_estados,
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
            Ticket.objects.select_related('empresa', 'area', 'prioridad')
            .filter(es_borrador=False)
            .order_by('-fecha_creacion')
        )

        if user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            if user.empresa_asignada:
                queryset = queryset.filter(empresa=user.empresa_asignada)
            else:
                queryset = queryset.none()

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

        fecha_desde = request.query_params.get('fecha_desde')
        if fecha_desde:
            queryset = queryset.filter(fecha_observacion__gte=fecha_desde)
            filtros_desc.append(f"Desde: {fecha_desde}")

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
        if codigo.isdigit():
            ticket = get_object_or_404(
                Ticket.objects.select_related('empresa', 'area', 'supervisor', 'supervisor__usuario', 'contrato', 'prioridad', 'creado_por'),
                pk=int(codigo),
            )
        else:
            ticket = get_object_or_404(
                Ticket.objects.select_related('empresa', 'area', 'supervisor', 'supervisor__usuario', 'contrato', 'prioridad', 'creado_por'),
                codigo__iexact=codigo,
            )

        if user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            if not user.empresa_asignada or user.empresa_asignada != ticket.empresa:
                return Response({"detail": "No tienes acceso a los tickets de otra empresa."}, status=status.HTTP_403_FORBIDDEN)

        pdf_bytes = generar_pdf_timeline_ticket(ticket, usuario_solicitante=user)

        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="ticket_{ticket.codigo}_bitacora.pdf"'
        return response
