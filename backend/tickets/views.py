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
from contratos.acceso import contratos_visibles
from contratos.models import Empresa, Contrato
from usuarios.models import RolUsuario, Usuario
from auditoria.models import AccionAuditoria
from auditoria.servicios import registrar_actividad, registrar_apertura_ticket
from .models import (
    Ticket,
    TicketActuacion,
    EstadoTicket,
    TipoActuacion,
    TicketEnlaceConsulta,
    Notificacion,
)
from .acceso import (
    es_administrador, obtener_ticket_visible, tickets_visibles,
    validar_area_creacion, filtrar_por_supervisor_respuesta,
)
from .serializers import (
    TicketListSerializer, UsuarioResumenSerializer,
    TicketDetailSerializer,
    TicketPublicoSerializer,
    optimizar_listado_tickets,
    CrearTicketSerializer,
    EditarTicketSerializer,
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
    editar_ticket_servicio,
    registrar_actuacion_servicio,
    generar_enlace_consulta_servicio,
    hoy_en_chile,
)
from .archivos import (
    MAX_ADJUNTOS,
    MAX_FOTOS,
    validar_archivo_adjunto,
    validar_archivo_foto,
)
from .validacion import fecha_query, texto_request


class StandardResultsPagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = 'page_size'
    max_page_size = 200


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
            OpenApiParameter('supervisor', OpenApiTypes.STR, description='ID de usuario, RUT o nombre del supervisor que respondió'),
            OpenApiParameter('contrato', OpenApiTypes.STR, description='Código o ID del contrato vinculado'),
            OpenApiParameter('creador', OpenApiTypes.STR, description='RUT o nombre del usuario creador'),
            OpenApiParameter('estado', OpenApiTypes.STR, description='Estado del ticket (ej: ABIERTO, RESPONDIDO)'),
            OpenApiParameter('prioridad', OpenApiTypes.STR, description='Prioridad (ej: NORMAL, URGENTE)'),
            OpenApiParameter('fecha_desde', OpenApiTypes.DATE, description='Fecha de creación desde (YYYY-MM-DD)'),
            OpenApiParameter('fecha_hasta', OpenApiTypes.DATE, description='Fecha de creación hasta (YYYY-MM-DD)'),
            OpenApiParameter('vencidos', OpenApiTypes.STR, description='1 para tickets fuera de plazo y no cerrados'),
            OpenApiParameter('abiertos', OpenApiTypes.STR, description='1 para excluir subsanados conformes y cerrados'),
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
                'empresa', 'area', 'supervisor', 'supervisor__usuario', 'contrato', 'prioridad', 'creado_por', 'responsable'
            )
            .order_by('-fecha_creacion')
        )

        queryset = tickets_visibles(user, queryset)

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
            queryset = filtrar_por_supervisor_respuesta(queryset, supervisor_param)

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

        # Filtros de fechas (por fecha de creación, como se etiqueta en la interfaz)
        fecha_desde = fecha_query(
            request.query_params.get('fecha_desde') or request.query_params.get('created_from'),
            'fecha_desde',
        )
        if fecha_desde:
            queryset = queryset.filter(fecha_creacion__date__gte=fecha_desde)

        fecha_hasta = fecha_query(
            request.query_params.get('fecha_hasta') or request.query_params.get('created_to'),
            'fecha_hasta',
        )
        if fecha_hasta:
            queryset = queryset.filter(fecha_creacion__date__lte=fecha_hasta)

        # Atajos del dashboard: pendientes de plazo y tickets aún no cerrados.
        estados_cerrados = (EstadoTicket.SUBSANADO_CONFORME, EstadoTicket.CERRADO)
        if request.query_params.get('abiertos') == '1':
            queryset = queryset.exclude(estado__in=estados_cerrados)
        if request.query_params.get('vencidos') == '1':
            queryset = (
                queryset.filter(fecha_vencimiento__lt=hoy_en_chile())
                .exclude(estado__in=estados_cerrados)
            )

        vencimiento_desde = fecha_query(
            request.query_params.get('vencimiento_desde') or request.query_params.get('due_from'),
            'vencimiento_desde',
        )
        if vencimiento_desde:
            queryset = queryset.filter(fecha_vencimiento__gte=vencimiento_desde)

        vencimiento_hasta = fecha_query(
            request.query_params.get('vencimiento_hasta') or request.query_params.get('due_to'),
            'vencimiento_hasta',
        )
        if vencimiento_hasta:
            queryset = queryset.filter(fecha_vencimiento__lte=vencimiento_hasta)

        cierre_desde = fecha_query(
            request.query_params.get('cierre_desde') or request.query_params.get('closed_from'),
            'cierre_desde',
        )
        if cierre_desde:
            queryset = queryset.filter(fecha_cierre__date__gte=cierre_desde)

        cierre_hasta = fecha_query(
            request.query_params.get('cierre_hasta') or request.query_params.get('closed_to'),
            'cierre_hasta',
        )
        if cierre_hasta:
            queryset = queryset.filter(fecha_cierre__date__lte=cierre_hasta)

        queryset = optimizar_listado_tickets(queryset)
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

        # 4. Resolver Área
        area = None
        if val.get('area_id'):
            area = Area.objects.filter(pk=val['area_id'], activo=True).first()
        elif val.get('area'):
            area = Area.objects.filter(nombre__iexact=val['area'], activo=True).first()
        elif es_administrador(user) or user.rol == RolUsuario.DIRECTOR:
            area = Area.objects.filter(activo=True).first()
        else:
            area = user.area
        validar_area_creacion(user, area)
        if area is None:
            return Response({'area': 'Selecciona un área municipal activa válida.'}, status=status.HTTP_400_BAD_REQUEST)

        responsable = None
        if val.get('responsable_id'):
            responsable = Usuario.objects.filter(pk=val['responsable_id']).first()
            if not responsable:
                return Response(
                    {'responsable_id': 'Selecciona un responsable municipal válido.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )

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
            prioridad=prioridad,
            descripcion=val['descripcion'],
            fecha_observacion=fecha_obs,
            contrato=contrato,
            responsable=responsable,
            es_borrador=val.get('es_borrador', False),
            direccion=val.get('direccion', ''),
            sector=val.get('sector', ''),
            referencia_ubicacion=val.get('referencia', ''),
            latitud=val.get('latitud'),
            longitud=val.get('longitud'),
            archivos_adjuntos=archivos,
        )

        resp_serializer = TicketDetailSerializer(ticket, context={'request': request})
        registrar_actividad(
            user,
            AccionAuditoria.CREAR_TICKET,
            entidad='Ticket',
            entidad_id=ticket.codigo,
            detalle='Creación de borrador' if ticket.es_borrador else 'Creación de ticket',
            metodo='POST',
            ruta=request.path,
            estado_http=201,
        )
        return Response(resp_serializer.data, status=status.HTTP_201_CREATED)


class TicketDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Obtener detalle de ticket por código o ID",
        responses={200: TicketDetailSerializer},
    )
    def get(self, request, codigo):
        ticket = obtener_ticket_visible(request.user, codigo)

        serializer = TicketDetailSerializer(ticket, context={'request': request})
        return Response(serializer.data)

    @extend_schema(
        summary="Editar los datos de un ticket dentro del plazo permitido",
        request=EditarTicketSerializer,
        responses={200: TicketDetailSerializer},
    )
    def patch(self, request, codigo):
        ticket = obtener_ticket_visible(request.user, codigo)
        serializer = EditarTicketSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        val = serializer.validated_data
        responsable = None
        if val.get('responsable_id'):
            responsable = Usuario.objects.filter(pk=val['responsable_id']).first()
            if not responsable:
                return Response(
                    {'responsable_id': 'Selecciona un responsable municipal válido.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        ticket = editar_ticket_servicio(
            ticket=ticket,
            usuario=request.user,
            empresa_rut=val.get('empresa_rut', ''),
            contrato_codigo=val.get('contrato', ''),
            area_nombre=val.get('area', ''),
            prioridad_nombre=val.get('prioridad', ''),
            responsable=responsable,
            fecha_observacion=val.get('fecha_observacion', ''),
            descripcion=val.get('descripcion', ''),
            direccion=val.get('direccion', ''),
            sector=val.get('sector', ''),
            referencia_ubicacion=val.get('referencia', ''),
            latitud=val.get('latitud'),
            longitud=val.get('longitud'),
        )
        return Response(TicketDetailSerializer(ticket, context={'request': request}).data)


class RegistrarVistaTicketView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary='Registrar la apertura del ticket',
        description='Registra una apertura real del detalle para la auditoría.',
        request=None,
        responses={204: None},
    )
    def post(self, request, codigo):
        ticket = obtener_ticket_visible(request.user, codigo)
        registrar_apertura_ticket(request.user, ticket, ruta=request.path)
        return Response(status=status.HTTP_204_NO_CONTENT)


class TicketActuacionesView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Registrar una nueva actuación en la bitácora del ticket",
        description="Permite ingresar respuestas de empresa, comentarios municipales, solicitud de subsanación, conformidad o cierre.",
        request=RegistrarActuacionRequestSerializer,
        responses={201: ActuacionSerializer},
    )
    def post(self, request, codigo):
        ticket = obtener_ticket_visible(request.user, codigo)
        user = request.user

        tipo = request.data.get('tipo')
        if tipo is not None and not isinstance(tipo, str):
            return Response(
                {"tipo": "El tipo debe ser una cadena."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not tipo:
            tipo = 'RESPUESTA' if user.rol == RolUsuario.SUPERVISOR_EMPRESA else 'COMENTARIO'

        texto = request.data.get('texto', '')
        if texto is None:
            texto = ''
        if not isinstance(texto, str):
            return Response(
                {"texto": "El texto debe ser una cadena."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        texto = texto.strip()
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
            dias_postergacion=request.data.get('dias_postergacion'),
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
        ticket = obtener_ticket_visible(request.user, codigo)
        texto = texto_request(request, 'texto', 'comment', default="Conformidad técnica otorgada.")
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
        ticket = obtener_ticket_visible(request.user, codigo)
        texto = texto_request(request, 'texto', 'comment', default="Ticket cerrado formalmente.")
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
        ticket = obtener_ticket_visible(request.user, codigo)
        texto = texto_request(request, 'texto', 'reason', default="Reapertura de ticket solicitada.")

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

        queryset = queryset.filter(ticket__in=tickets_visibles(user))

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
        ticket = obtener_ticket_visible(user, codigo)
        enlace = generar_enlace_consulta_servicio(ticket, user)
        return Response({"token": enlace.token}, status=status.HTTP_200_OK)


class ConsultaPublicaTicketView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        summary="Consultar ticket mediante token público",
        description="Permite el acceso anónimo y seguro a la ficha pública de un ticket fiscalizado.",
        responses={200: TicketPublicoSerializer},
    )
    def get(self, request, token):
        with transaction.atomic():
            enlace = get_object_or_404(
                TicketEnlaceConsulta.objects.select_for_update().select_related(
                    'ticket__empresa', 'ticket__area', 'ticket__prioridad',
                ),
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

            serializer = TicketPublicoSerializer(ticket, context={'request': request, 'consulta_publica': True})
            datos = serializer.data
            enlace.activo = False
            enlace.save(update_fields=['activo'])

        registrar_actividad(
            None,
            AccionAuditoria.VER_TICKET_PUBLICO,
            entidad='Ticket',
            entidad_id=ticket.codigo,
            detalle='Acceso mediante enlace de consulta pública',
            metodo='GET',
            ruta='/api/consulta/<token>/',
            estado_http=200,
        )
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
        qs = Notificacion.objects.filter(
            usuario=user,
        ).filter(
            Q(ticket__in=tickets_visibles(user))
            | Q(contrato__in=contratos_visibles(user))
        ).select_related('ticket', 'contrato').order_by('-created_at')

        no_leidas = qs.filter(leida=False).count()
        try:
            page_size = int(request.query_params.get('page_size', 8))
        except (ValueError, TypeError):
            page_size = 8
        try:
            page = int(request.query_params.get('page', 1))
        except (ValueError, TypeError):
            page = 1
        page_size = max(1, min(page_size, 200))
        page = max(1, page)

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

        qs = Notificacion.objects.filter(usuario=user, leida=False).filter(
            Q(ticket__in=tickets_visibles(user))
            | Q(contrato__in=contratos_visibles(user))
        )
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
                'empresa', 'area', 'supervisor', 'supervisor__usuario',
                'contrato', 'prioridad', 'creado_por', 'responsable',
            )
            .filter(es_borrador=False)
            .order_by('-fecha_creacion')
        )

        queryset = tickets_visibles(user, queryset)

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
            queryset = filtrar_por_supervisor_respuesta(queryset, supervisor)

        contrato = request.query_params.get('contrato')
        if contrato:
            queryset = queryset.filter(
                Q(contrato__codigo__iexact=contrato)
                | Q(contrato__nombre__icontains=contrato)
                | Q(contrato_id=int(contrato) if contrato.isdigit() else -1)
            )

        fecha_desde = fecha_query(request.query_params.get('fecha_desde'), 'fecha_desde')
        if fecha_desde:
            queryset = queryset.filter(fecha_creacion__date__gte=fecha_desde)

        fecha_hasta = fecha_query(request.query_params.get('fecha_hasta'), 'fecha_hasta')
        if fecha_hasta:
            queryset = queryset.filter(fecha_creacion__date__lte=fecha_hasta)

        alcance = request.query_params.get('alcance', 'resumen')
        detalle = alcance == 'detalle'
        queryset = optimizar_listado_tickets(queryset, detalle=detalle)
        if detalle:
            queryset = queryset.prefetch_related('adjuntos')
        serializer_class = TicketDetailSerializer if detalle else TicketListSerializer

        paginator = StandardResultsPagination()
        paginated_qs = paginator.paginate_queryset(queryset, request)
        serializer = serializer_class(paginated_qs, many=True, context={'request': request})
        return paginator.get_paginated_response(serializer.data)


LIMITE_BORRADORES = 5


def _eliminar_borrador_con_archivos(borrador):
    for campo in (borrador.fotos.all(), borrador.adjuntos.all()):
        for archivo in campo:
            archivo.archivo.delete(save=False)
    borrador.delete()


def _purgar_borradores_excedentes(usuario):
    sobrantes = BorradorTicket.objects.filter(usuario=usuario).order_by('-updated_at')[LIMITE_BORRADORES:]
    for borrador in list(sobrantes):
        _eliminar_borrador_con_archivos(borrador)


class BorradorListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        with transaction.atomic():
            Usuario.objects.select_for_update().get(pk=request.user.pk)
            _purgar_borradores_excedentes(request.user)
            borradores = list(BorradorTicket.objects.filter(usuario=request.user).order_by('-updated_at'))
        serializer = BorradorSerializer(borradores, many=True, context={'request': request})
        return Response(serializer.data)

    def post(self, request):
        datos = request.data.get('datos', {})
        with transaction.atomic():
            Usuario.objects.select_for_update().get(pk=request.user.pk)
            borrador = BorradorTicket.objects.create(
                usuario=request.user,
                datos=datos,
                version=1,
            )
            _purgar_borradores_excedentes(request.user)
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
        forzar = bool(request.data.get('forzar', False))
        with transaction.atomic():
            borrador = get_object_or_404(
                BorradorTicket.objects.select_for_update(),
                pk=pk,
                usuario=request.user,
            )
            version_cliente = request.data.get('version', borrador.version)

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
        _eliminar_borrador_con_archivos(borrador)
        return Response(status=status.HTTP_204_NO_CONTENT)


class BorradorFotoView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        borrador = get_object_or_404(BorradorTicket, pk=pk, usuario=request.user)
        archivo = request.FILES.get('archivo')
        if not archivo:
            return Response({"detail": "Archivo requerido"}, status=status.HTTP_400_BAD_REQUEST)
        if borrador.fotos.count() >= MAX_FOTOS:
            return Response(
                {"detail": f"Puedes adjuntar hasta {MAX_FOTOS} fotografías por borrador."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        validar_archivo_foto(archivo)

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
        if foto.archivo:
            foto.archivo.delete(save=False)
        foto.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class BorradorAdjuntoView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        borrador = get_object_or_404(BorradorTicket, pk=pk, usuario=request.user)
        archivo = request.FILES.get('archivo')
        if not archivo:
            return Response({"detail": "Archivo requerido"}, status=status.HTTP_400_BAD_REQUEST)
        if borrador.adjuntos.count() >= MAX_ADJUNTOS:
            return Response(
                {"detail": f"Puedes adjuntar hasta {MAX_ADJUNTOS} antecedentes por borrador."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        validar_archivo_adjunto(archivo)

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
        if adjunto.archivo:
            adjunto.archivo.delete(save=False)
        adjunto.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class SupervisoresRespuestaListView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(summary='Listar autores de respuestas en tickets visibles', responses={200: UsuarioResumenSerializer(many=True)})
    def get(self, request):
        respuestas = TicketActuacion.objects.filter(
            ticket__in=tickets_visibles(request.user), tipo=TipoActuacion.RESPUESTA_EMPRESA,
        )
        usuarios = Usuario.objects.filter(pk__in=respuestas.values('usuario_id')).order_by('nombre', 'pk')
        return Response(UsuarioResumenSerializer(usuarios, many=True).data)
