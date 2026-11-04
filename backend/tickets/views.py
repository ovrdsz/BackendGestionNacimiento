from datetime import datetime, date
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema, OpenApiParameter, OpenApiTypes

from configuracion.models import Area, Prioridad
from contratos.models import Empresa, Supervisor, Contrato
from usuarios.models import RolUsuario
from .models import (
    Ticket,
    TicketActuacion,
    EstadoTicket,
    TipoActuacion,
    TicketEnlaceConsulta,
    Notificacion,
)
from .serializers import (
    TicketListSerializer,
    TicketDetailSerializer,
    CrearTicketSerializer,
    ActuacionSerializer,
    ActuacionRecienteSerializer,
    RegistrarActuacionRequestSerializer,
    ComentarioAccionRequestSerializer,
    ReabrirRequestSerializer,
    EnlaceConsultaResponseSerializer,
    NotificacionSerializer,
    MarcarNotificacionesRequestSerializer,
)
from .servicios import (
    crear_ticket_servicio,
    registrar_actuacion_servicio,
    generar_enlace_consulta_servicio,
    hoy_en_chile,
)


class StandardResultsPagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = 'page_size'
    max_page_size = 200


def obtener_ticket_por_codigo_o_id(identificador: str) -> Ticket:
    """Busca un ticket por su código visible (ej: FIS-2026-0001) o por su ID numérico."""
    if identificador.isdigit():
        return get_object_or_404(
            Ticket.objects.select_related(
                'empresa', 'area', 'supervisor', 'supervisor__usuario', 'contrato', 'prioridad', 'creado_por'
            ),
            pk=int(identificador),
        )
    return get_object_or_404(
        Ticket.objects.select_related(
            'empresa', 'area', 'supervisor', 'supervisor__usuario', 'contrato', 'prioridad', 'creado_por'
        ),
        codigo__iexact=identificador,
    )


class TicketListCreateView(APIView):
    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsPagination

    @extend_schema(
        summary="Listar tickets con filtros y paginación",
        description="Retorna el listado paginado de tickets según rol institucional y filtros proporcionados.",
        parameters=[
            OpenApiParameter('q', OpenApiTypes.STR, description='Búsqueda libre por código, descripción o empresa'),
            OpenApiParameter('codigo', OpenApiTypes.STR, description='Filtrar por código exacto o parcial'),
            OpenApiParameter('empresa', OpenApiTypes.STR, description='RUT o nombre de la empresa'),
            OpenApiParameter('area', OpenApiTypes.STR, description='Nombre del área municipal'),
            OpenApiParameter('supervisor', OpenApiTypes.STR, description='RUT o nombre del supervisor'),
            OpenApiParameter('contrato', OpenApiTypes.STR, description='Código o ID del contrato vinculado'),
            OpenApiParameter('creador', OpenApiTypes.STR, description='RUT o nombre del usuario creador'),
            OpenApiParameter('estado', OpenApiTypes.STR, description='Estado del ticket (ej: ABIERTO, RESPONDIDO)'),
            OpenApiParameter('prioridad', OpenApiTypes.STR, description='Prioridad (ej: NORMAL, URGENTE)'),
            OpenApiParameter('fecha_desde', OpenApiTypes.DATE, description='Fecha observación desde (YYYY-MM-DD)'),
            OpenApiParameter('fecha_hasta', OpenApiTypes.DATE, description='Fecha observación hasta (YYYY-MM-DD)'),
            OpenApiParameter('vencimiento_desde', OpenApiTypes.DATE, description='Vencimiento desde (YYYY-MM-DD)'),
            OpenApiParameter('vencimiento_hasta', OpenApiTypes.DATE, description='Vencimiento hasta (YYYY-MM-DD)'),
            OpenApiParameter('cierre_desde', OpenApiTypes.DATE, description='Fecha de cierre desde (YYYY-MM-DD)'),
            OpenApiParameter('cierre_hasta', OpenApiTypes.DATE, description='Fecha de cierre hasta (YYYY-MM-DD)'),
            OpenApiParameter('page', OpenApiTypes.INT, description='Número de página'),
            OpenApiParameter('page_size', OpenApiTypes.INT, description='Cantidad por página (por defecto 10)'),
        ],
        responses={200: TicketListSerializer(many=True)},
    )
    def get(self, request):
        user = request.user
        queryset = (
            Ticket.objects.select_related(
                'empresa', 'area', 'supervisor', 'supervisor__usuario', 'contrato', 'prioridad', 'creado_por'
            )
            .order_by('-fecha_creacion')
        )

        # Regla de seguridad por rol
        if user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            # Los supervisores sólo ven tickets asociados a sus contratos o asignados a ellos
            queryset = queryset.filter(
                Q(supervisor__usuario=user) | Q(contrato__supervisor__usuario=user),
                es_borrador=False,
            ).distinct()
        else:
            # Usuarios municipales no ven borradores ajenos salvo que sean propios o superusuarios
            if not user.is_staff and user.rol != RolUsuario.ADMINISTRADOR:
                queryset = queryset.filter(Q(es_borrador=False) | Q(creado_por=user))

        # Filtros de búsqueda
        q = request.query_params.get('q') or request.query_params.get('search')
        if q:
            queryset = queryset.filter(
                Q(codigo__icontains=q)
                | Q(descripcion__icontains=q)
                | Q(empresa__nombre__icontains=q)
                | Q(sector__icontains=q)
                | Q(direccion__icontains=q)
            )

        codigo = request.query_params.get('codigo')
        if codigo:
            queryset = queryset.filter(codigo__icontains=codigo)

        empresa_param = request.query_params.get('empresa') or request.query_params.get('company_id')
        if empresa_param:
            queryset = queryset.filter(
                Q(empresa__rut__iexact=empresa_param)
                | Q(empresa__nombre__icontains=empresa_param)
                | Q(empresa_id=int(empresa_param) if empresa_param.isdigit() else -1)
            )

        area_param = request.query_params.get('area') or request.query_params.get('area_id')
        if area_param:
            queryset = queryset.filter(
                Q(area__nombre__icontains=area_param)
                | Q(area_id=int(area_param) if area_param.isdigit() else -1)
            )

        supervisor_param = request.query_params.get('supervisor') or request.query_params.get('supervisor_id')
        if supervisor_param:
            queryset = queryset.filter(
                Q(supervisor__usuario__rut__iexact=supervisor_param)
                | Q(supervisor__usuario__nombre__icontains=supervisor_param)
                | Q(supervisor_id=int(supervisor_param) if supervisor_param.isdigit() else -1)
            )

        contrato_param = request.query_params.get('contrato') or request.query_params.get('contract_id')
        if contrato_param:
            queryset = queryset.filter(
                Q(contrato__codigo__iexact=contrato_param)
                | Q(contrato__nombre__icontains=contrato_param)
                | Q(contrato_id=int(contrato_param) if contrato_param.isdigit() else -1)
            )

        creador_param = request.query_params.get('creador') or request.query_params.get('creator_id')
        if creador_param:
            queryset = queryset.filter(
                Q(creado_por__rut__iexact=creador_param)
                | Q(creado_por__nombre__icontains=creador_param)
                | Q(creado_por_id=int(creador_param) if creador_param.isdigit() else -1)
            )

        estado = request.query_params.get('estado') or request.query_params.get('status')
        if estado:
            estados_lista = [e.strip().upper() for e in estado.split(',') if e.strip()]
            if estados_lista:
                queryset = queryset.filter(estado__in=estados_lista)

        prioridad = request.query_params.get('prioridad') or request.query_params.get('priority')
        if prioridad:
            p_normalizada = prioridad.replace('_', ' ').strip()
            queryset = queryset.filter(
                Q(prioridad__nombre__iexact=prioridad)
                | Q(prioridad__nombre__iexact=p_normalizada)
            )

        # Filtros de fechas
        fecha_desde = request.query_params.get('fecha_desde') or request.query_params.get('created_from')
        if fecha_desde:
            queryset = queryset.filter(fecha_observacion__gte=fecha_desde)

        fecha_hasta = request.query_params.get('fecha_hasta') or request.query_params.get('created_to')
        if fecha_hasta:
            queryset = queryset.filter(fecha_observacion__lte=fecha_hasta)

        vencimiento_desde = request.query_params.get('vencimiento_desde') or request.query_params.get('due_from')
        if vencimiento_desde:
            queryset = queryset.filter(fecha_vencimiento__gte=vencimiento_desde)

        vencimiento_hasta = request.query_params.get('vencimiento_hasta') or request.query_params.get('due_to')
        if vencimiento_hasta:
            queryset = queryset.filter(fecha_vencimiento__lte=vencimiento_hasta)

        cierre_desde = request.query_params.get('cierre_desde') or request.query_params.get('closed_from')
        if cierre_desde:
            queryset = queryset.filter(fecha_cierre__date__gte=cierre_desde)

        cierre_hasta = request.query_params.get('cierre_hasta') or request.query_params.get('closed_to')
        if cierre_hasta:
            queryset = queryset.filter(fecha_cierre__date__lte=cierre_hasta)

        paginator = self.pagination_class()
        page = paginator.paginate_queryset(queryset, request)
        serializer = TicketListSerializer(page, many=True, context={'request': request})
        return paginator.get_paginated_response(serializer.data)

    @extend_schema(
        summary="Crear un nuevo ticket de fiscalización",
        description="Permite a un funcionario municipal autorizado crear una nueva observación o borrador.",
        request=CrearTicketSerializer,
        responses={201: TicketDetailSerializer},
    )
    def post(self, request):
        user = request.user
        if user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            return Response(
                {"detail": "Los supervisores de empresas contratistas no pueden emitir observaciones de fiscalización."},
                status=status.HTTP_403_FORBIDDEN,
            )

        data = request.data
        serializer = CrearTicketSerializer(data=data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        val = serializer.validated_data

        # 1. Resolver Empresa
        empresa = None
        if val.get('empresa_id'):
            empresa = Empresa.objects.filter(pk=val['empresa_id']).first()
        elif val.get('empresa_rut'):
            rut_clean = val['empresa_rut'].replace('.', '').replace('-', '').strip()
            empresa = Empresa.objects.filter(
                Q(rut__iexact=val['empresa_rut']) | Q(rut__icontains=rut_clean)
            ).first()

        if not empresa:
            return Response({"empresa_rut": "Empresa no encontrada o no válida."}, status=status.HTTP_400_BAD_REQUEST)

        if not empresa.activo:
            return Response({"empresa_rut": "La empresa está inactiva."}, status=status.HTTP_400_BAD_REQUEST)

        # 2. Resolver Contrato vigente de la empresa
        hoy = hoy_en_chile()
        contrato_vigente = Contrato.objects.filter(
            empresa=empresa,
            activo=True,
            fecha_inicio__lte=hoy,
            fecha_termino__gte=hoy,
        ).first()

        if not contrato_vigente:
            return Response(
                {"contrato": "La empresa seleccionada no cuenta con un contrato vigente activo."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        contrato = contrato_vigente

        # 3. Resolver Supervisor (se asigna el supervisor del contrato vigente)
        supervisor = contrato_vigente.supervisor
        if not supervisor:
            if val.get('supervisor_id'):
                supervisor = Supervisor.objects.filter(pk=val['supervisor_id'], empresa=empresa).first()
            elif val.get('supervisor_rut'):
                rut_sup = val['supervisor_rut'].replace('.', '').replace('-', '').strip()
                supervisor = Supervisor.objects.filter(
                    empresa=empresa
                ).filter(
                    Q(usuario__rut__iexact=val['supervisor_rut']) | Q(usuario__rut__icontains=rut_sup)
                ).first()

        if not supervisor:
            return Response(
                {"supervisor_rut": "El contrato vigente no tiene un supervisor asignado."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 4. Resolver Área
        area = None
        if val.get('area_id'):
            area = Area.objects.filter(pk=val['area_id']).first()
        elif val.get('area'):
            area = Area.objects.filter(
                Q(nombre__iexact=val['area']) | Q(nombre__icontains=val['area'])
            ).first()

        if not area:
            area = Area.objects.first()

        # 5. Resolver Prioridad
        p_str = val['prioridad'].replace('_', ' ').strip()
        prioridad = Prioridad.objects.filter(
            Q(nombre__iexact=val['prioridad']) | Q(nombre__iexact=p_str)
        ).first()

        if not prioridad:
            prioridad = Prioridad.objects.filter(nombre__iexact="Normal").first() or Prioridad.objects.first()

        # 6. Parsear Fecha Observación
        fecha_obs_str = val['fecha_observacion']
        try:
            if 'T' in fecha_obs_str:
                fecha_obs = datetime.fromisoformat(fecha_obs_str.replace('Z', '+00:00')).date()
            else:
                fecha_obs = date.fromisoformat(fecha_obs_str[:10])
        except Exception:
            fecha_obs = hoy_en_chile()

        # 7. Archivos adjuntos
        fotos_list = request.FILES.getlist('fotos')
        adjuntos_list = request.FILES.getlist('adjuntos')
        archivos = (fotos_list + adjuntos_list) if (fotos_list or adjuntos_list) else request.FILES.getlist('archivos')

        ticket = crear_ticket_servicio(
            creador=user,
            empresa=empresa,
            area=area,
            supervisor=supervisor,
            prioridad=prioridad,
            descripcion=val['descripcion'],
            fecha_observacion=fecha_obs,
            contrato=contrato,
            es_borrador=val.get('es_borrador', False),
            direccion=val.get('direccion', ''),
            sector=val.get('sector', ''),
            referencia_ubicacion=val.get('referencia', ''),
            latitud=val.get('latitud'),
            longitud=val.get('longitud'),
            archivos_adjuntos=archivos,
        )

        resp_serializer = TicketDetailSerializer(ticket, context={'request': request})
        return Response(resp_serializer.data, status=status.HTTP_201_CREATED)


class TicketDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Obtener detalle de ticket por código o ID",
        responses={200: TicketDetailSerializer},
    )
    def get(self, request, codigo):
        ticket = obtener_ticket_por_codigo_o_id(codigo)
        user = request.user

        # Control de acceso por rol
        if user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            es_su_ticket = (
                (ticket.supervisor and ticket.supervisor.usuario == user)
                or (ticket.contrato and ticket.contrato.supervisor and ticket.contrato.supervisor.usuario == user)
            )
            if not es_su_ticket:
                return Response({"detail": "No tienes acceso a este ticket."}, status=status.HTTP_403_FORBIDDEN)
            if ticket.es_borrador:
                return Response({"detail": "Ticket no encontrado."}, status=status.HTTP_404_NOT_FOUND)

        serializer = TicketDetailSerializer(ticket, context={'request': request})
        return Response(serializer.data)


class TicketActuacionesView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Registrar una nueva actuación en la bitácora del ticket",
        description="Permite ingresar respuestas de empresa, comentarios municipales, solicitud de subsanación, conformidad o cierre.",
        request=RegistrarActuacionRequestSerializer,
        responses={201: ActuacionSerializer},
    )
    def post(self, request, codigo):
        ticket = obtener_ticket_por_codigo_o_id(codigo)
        user = request.user

        # Control de acceso empresa
        if user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            es_su_ticket = (
                (ticket.supervisor and ticket.supervisor.usuario == user)
                or (ticket.contrato and ticket.contrato.supervisor and ticket.contrato.supervisor.usuario == user)
            )
            if not es_su_ticket:
                return Response({"detail": "No tienes permiso para interactuar con este ticket."}, status=status.HTTP_403_FORBIDDEN)

        tipo = request.data.get('tipo')
        if not tipo:
            tipo = 'RESPUESTA' if user.rol == RolUsuario.SUPERVISOR_EMPRESA else 'COMENTARIO'

        texto = request.data.get('texto', '').strip()
        fotos_list = request.FILES.getlist('fotos')
        adjuntos_list = request.FILES.getlist('adjuntos')
        archivos = (fotos_list + adjuntos_list) if (fotos_list or adjuntos_list) else request.FILES.getlist('archivos')

        if not texto and not archivos:
            return Response(
                {"detail": "Debes ingresar un comentario o adjuntar al menos un archivo."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        actuacion = registrar_actuacion_servicio(
            ticket=ticket,
            usuario=user,
            tipo=tipo,
            texto=texto,
            archivos=archivos,
        )

        serializer = ActuacionSerializer(actuacion, context={'request': request})
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class ConformidadTicketView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Visar conformidad técnica del ticket",
        request=ComentarioAccionRequestSerializer,
        responses={200: ActuacionSerializer},
    )
    def post(self, request, codigo):
        ticket = obtener_ticket_por_codigo_o_id(codigo)
        texto = request.data.get('texto') or request.data.get('comment') or "Conformidad técnica otorgada."
        archivos = request.FILES.getlist('fotos')

        actuacion = registrar_actuacion_servicio(
            ticket=ticket,
            usuario=request.user,
            tipo=TipoActuacion.CONFORMIDAD,
            texto=texto,
            archivos=archivos,
        )

        serializer = ActuacionSerializer(actuacion, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)


class CerrarTicketView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Cerrar ticket formalmente",
        request=ComentarioAccionRequestSerializer,
        responses={200: ActuacionSerializer},
    )
    def post(self, request, codigo):
        ticket = obtener_ticket_por_codigo_o_id(codigo)
        texto = request.data.get('texto') or request.data.get('comment') or "Ticket cerrado formalmente."
        archivos = request.FILES.getlist('fotos')

        actuacion = registrar_actuacion_servicio(
            ticket=ticket,
            usuario=request.user,
            tipo=TipoActuacion.CIERRE,
            texto=texto,
            archivos=archivos,
        )

        serializer = ActuacionSerializer(actuacion, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)


class ReabrirTicketView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Reabrir ticket cerrado",
        request=ReabrirRequestSerializer,
        responses={200: ActuacionSerializer},
    )
    def post(self, request, codigo):
        ticket = obtener_ticket_por_codigo_o_id(codigo)
        texto = request.data.get('texto') or request.data.get('reason') or "Reapertura de ticket solicitada."

        actuacion = registrar_actuacion_servicio(
            ticket=ticket,
            usuario=request.user,
            tipo=TipoActuacion.REAPERTURA,
            texto=texto,
        )

        serializer = ActuacionSerializer(actuacion, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)


class ActuacionesRecientesListView(APIView):
    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsPagination

    @extend_schema(
        summary="Listar actuaciones recientes de la plataforma",
        description="Retorna las últimas actuaciones de bitácora para mostrar en el feed o dashboard.",
        responses={200: ActuacionRecienteSerializer(many=True)},
    )
    def get(self, request):
        user = request.user
        queryset = (
            TicketActuacion.objects.select_related('ticket', 'usuario', 'ticket__empresa')
            .prefetch_related('adjuntos')
            .order_by('-created_at')
        )

        if user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            queryset = queryset.filter(
                Q(ticket__supervisor__usuario=user) | Q(ticket__contrato__supervisor__usuario=user),
                ticket__es_borrador=False,
            ).distinct()
        else:
            if not user.is_staff and user.rol != RolUsuario.ADMINISTRADOR:
                queryset = queryset.filter(Q(ticket__es_borrador=False) | Q(ticket__creado_por=user))

        paginator = self.pagination_class()
        page = paginator.paginate_queryset(queryset, request)
        serializer = ActuacionRecienteSerializer(page, many=True, context={'request': request})
        return paginator.get_paginated_response(serializer.data)


class GenerarEnlaceConsultaView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Generar enlace o token de consulta pública",
        request=None,
        responses={200: EnlaceConsultaResponseSerializer},
    )
    def post(self, request, codigo):
        user = request.user
        if user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            return Response(
                {"detail": "Los supervisores de empresa no pueden generar enlaces públicos."},
                status=status.HTTP_403_FORBIDDEN,
            )
        ticket = obtener_ticket_por_codigo_o_id(codigo)
        enlace = generar_enlace_consulta_servicio(ticket, user)
        return Response({"token": enlace.token}, status=status.HTTP_200_OK)


class ConsultaPublicaTicketView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        summary="Consultar ticket mediante token público",
        description="Permite el acceso anónimo y seguro a la ficha pública de un ticket fiscalizado.",
        responses={200: TicketDetailSerializer},
    )
    def get(self, request, token):
        with transaction.atomic():
            enlace = get_object_or_404(
                TicketEnlaceConsulta.objects.select_for_update(),
                token=token,
                activo=True,
            )

            if enlace.expira_en and enlace.expira_en <= timezone.now():
                enlace.activo = False
                enlace.save(update_fields=['activo'])
                return Response(
                    {"detail": "Enlace de consulta expirado."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            ticket = enlace.ticket
            if ticket.es_borrador:
                return Response({"detail": "Ticket no disponible para consulta pública."}, status=status.HTTP_404_NOT_FOUND)

            serializer = TicketDetailSerializer(ticket, context={'request': request})
            datos = serializer.data
            enlace.activo = False
            enlace.save(update_fields=['activo'])

        return Response(datos, status=status.HTTP_200_OK)


class NotificacionesListView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Listar notificaciones del usuario autenticado",
        description="Retorna el contador de no leídas y el listado de notificaciones.",
        parameters=[
            OpenApiParameter('page_size', OpenApiTypes.INT, description='Cantidad de notificaciones a recuperar'),
        ],
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        user = request.user
        qs = Notificacion.objects.filter(usuario=user).select_related('ticket').order_by('-created_at')

        no_leidas = qs.filter(leida=False).count()
        try:
            page_size = int(request.query_params.get('page_size', 8))
            page = max(1, int(request.query_params.get('page', 1)))
        except (ValueError, TypeError):
            page_size = 8
            page = 1

        total = qs.count()
        inicio = (page - 1) * page_size
        items = qs[inicio:inicio + page_size]
        serializer = NotificacionSerializer(items, many=True, context={'request': request})

        return Response({
            "count": total,
            "next": page + 1 if inicio + page_size < total else None,
            "previous": page - 1 if page > 1 else None,
            "no_leidas": no_leidas,
            "results": serializer.data,
        })


class MarcarNotificacionesLeidasView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Marcar notificaciones como leídas",
        request=MarcarNotificacionesRequestSerializer,
        responses={200: OpenApiTypes.OBJECT},
    )
    def post(self, request):
        user = request.user
        ids = request.data.get('ids')

        qs = Notificacion.objects.filter(usuario=user, leida=False)
        if ids and isinstance(ids, list):
            qs = qs.filter(id__in=ids)

        qs.update(leida=True)
        return Response({"ok": True}, status=status.HTTP_200_OK)


from .models import BorradorTicket, FotoBorrador, AdjuntoBorrador
from .serializers import BorradorSerializer, FotoBorradorSerializer, AdjuntoBorradorSerializer


class ReporteTicketsView(APIView):
    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsPagination

    def get(self, request):
        user = request.user
        queryset = (
            Ticket.objects.select_related(
                'empresa', 'area', 'supervisor', 'contrato', 'prioridad', 'creado_por'
            )
            .prefetch_related('adjuntos', 'actuaciones')
            .filter(es_borrador=False)
            .order_by('-fecha_creacion')
        )

        if user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            queryset = queryset.filter(
                Q(supervisor__usuario=user) | Q(contrato__supervisor__usuario=user)
            ).distinct()

        empresa = request.query_params.get('empresa')
        if empresa:
            queryset = queryset.filter(
                Q(empresa__rut__iexact=empresa) | Q(empresa__nombre__icontains=empresa)
            )

        area = request.query_params.get('area')
        if area:
            queryset = queryset.filter(area__nombre__icontains=area)

        estado = request.query_params.get('estado')
        if estado:
            queryset = queryset.filter(estado__in=[
                valor.strip().upper() for valor in estado.split(',') if valor.strip()
            ])

        supervisor = request.query_params.get('supervisor')
        if supervisor:
            queryset = queryset.filter(
                Q(supervisor__usuario__rut__iexact=supervisor)
                | Q(supervisor__usuario__nombre__icontains=supervisor)
            )

        contrato = request.query_params.get('contrato')
        if contrato:
            queryset = queryset.filter(
                Q(contrato__codigo__iexact=contrato)
                | Q(contrato__nombre__icontains=contrato)
                | Q(contrato_id=int(contrato) if contrato.isdigit() else -1)
            )

        fecha_desde = request.query_params.get('fecha_desde')
        if fecha_desde:
            queryset = queryset.filter(fecha_observacion__gte=fecha_desde)

        fecha_hasta = request.query_params.get('fecha_hasta')
        if fecha_hasta:
            queryset = queryset.filter(fecha_observacion__lte=fecha_hasta)

        alcance = request.query_params.get('alcance', 'resumen')
        serializer_class = TicketDetailSerializer if alcance == 'detalle' else TicketListSerializer

        paginator = StandardResultsPagination()
        paginated_qs = paginator.paginate_queryset(queryset, request)
        serializer = serializer_class(paginated_qs, many=True, context={'request': request})
        return paginator.get_paginated_response(serializer.data)


class BorradorListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        borradores = BorradorTicket.objects.filter(usuario=request.user).order_by('-updated_at')
        serializer = BorradorSerializer(borradores, many=True, context={'request': request})
        return Response(serializer.data)

    def post(self, request):
        datos = request.data.get('datos', {})
        borrador = BorradorTicket.objects.create(
            usuario=request.user,
            datos=datos,
            version=1,
        )
        serializer = BorradorSerializer(borrador, context={'request': request})
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class BorradorDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get_object(self, pk, user):
        return get_object_or_404(BorradorTicket, pk=pk, usuario=user)

    def get(self, request, pk):
        borrador = self.get_object(pk, request.user)
        serializer = BorradorSerializer(borrador, context={'request': request})
        return Response(serializer.data)

    def patch(self, request, pk):
        borrador = self.get_object(pk, request.user)
        version_cliente = request.data.get('version', borrador.version)
        forzar = request.data.get('forzar', False)

        if not forzar and version_cliente != borrador.version:
            serializer = BorradorSerializer(borrador, context={'request': request})
            return Response(
                {
                    "detail": "Conflicto de concurrencia al actualizar el borrador.",
                    "borrador": serializer.data,
                },
                status=status.HTTP_409_CONFLICT,
            )

        if 'datos' in request.data:
            borrador.datos = request.data['datos']
        borrador.version += 1
        borrador.save()
        serializer = BorradorSerializer(borrador, context={'request': request})
        return Response(serializer.data)

    def delete(self, request, pk):
        borrador = self.get_object(pk, request.user)
        borrador.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class BorradorFotoView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        borrador = get_object_or_404(BorradorTicket, pk=pk, usuario=request.user)
        archivo = request.FILES.get('archivo')
        if not archivo:
            return Response({"detail": "Archivo requerido"}, status=status.HTTP_400_BAD_REQUEST)

        orden = borrador.fotos.count() + 1
        foto = FotoBorrador.objects.create(
            borrador=borrador,
            nombre_original=archivo.name,
            tamano=archivo.size,
            orden=orden,
            archivo=archivo,
        )
        serializer = FotoBorradorSerializer(foto, context={'request': request})
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    def delete(self, request, pk, archivo_id):
        borrador = get_object_or_404(BorradorTicket, pk=pk, usuario=request.user)
        foto = get_object_or_404(FotoBorrador, pk=archivo_id, borrador=borrador)
        foto.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class BorradorAdjuntoView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        borrador = get_object_or_404(BorradorTicket, pk=pk, usuario=request.user)
        archivo = request.FILES.get('archivo')
        if not archivo:
            return Response({"detail": "Archivo requerido"}, status=status.HTTP_400_BAD_REQUEST)

        orden = borrador.adjuntos.count() + 1
        adjunto = AdjuntoBorrador.objects.create(
            borrador=borrador,
            nombre_original=archivo.name,
            tamano=archivo.size,
            tipo=archivo.content_type if hasattr(archivo, 'content_type') else 'application/octet-stream',
            orden=orden,
            archivo=archivo,
        )
        serializer = AdjuntoBorradorSerializer(adjunto, context={'request': request})
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    def delete(self, request, pk, archivo_id):
        borrador = get_object_or_404(BorradorTicket, pk=pk, usuario=request.user)
        adjunto = get_object_or_404(AdjuntoBorrador, pk=archivo_id, borrador=borrador)
        adjunto.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
