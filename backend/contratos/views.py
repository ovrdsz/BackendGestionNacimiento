from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.permissions import BasePermission, IsAuthenticated, SAFE_METHODS
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema, OpenApiParameter, OpenApiTypes

from configuracion.servicios import (
    codigo_contrato_automatico,
    plantilla_codigo_contrato,
)
from usuarios.models import RolUsuario
from usuarios.acceso import empresa_supervisor_id, puede_modificar_contratos
from usuarios.permisos import LecturaAutenticadaOAdministrador
from .models import Empresa, Supervisor, Contrato, OrdenCompra
from .serializers import (
    EmpresaSerializer,
    SupervisorSerializer,
    ContratoListSerializer,
    ContratoDetailSerializer,
    OrdenCompraSerializer,
)
from .notificaciones import notificar_actualizacion_contrato


class SupervisorSoloLectura(BasePermission):
    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return bool(request.user and request.user.is_authenticated and request.user.is_active)
        return puede_modificar_contratos(request.user)


@extend_schema(summary="Configuración de códigos de contrato")
class ContratoConfiguracionView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({
            'codigo_automatico': codigo_contrato_automatico(),
            'codigo_plantilla': plantilla_codigo_contrato(),
        })


@extend_schema(summary="Listar y crear empresas contratistas")
class EmpresaListCreateView(generics.ListCreateAPIView):
    permission_classes = [LecturaAutenticadaOAdministrador]
    serializer_class = EmpresaSerializer
    pagination_class = None

    def get_queryset(self):
        user = self.request.user
        if user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            return Empresa.objects.filter(pk=empresa_supervisor_id(user))
        return Empresa.objects.filter(activo=True).order_by('nombre')


@extend_schema(summary="Detalle y edición de empresa")
class EmpresaDetailView(generics.RetrieveUpdateAPIView):
    permission_classes = [LecturaAutenticadaOAdministrador]
    serializer_class = EmpresaSerializer
    queryset = Empresa.objects.all()

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request.user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            return qs.filter(pk=empresa_supervisor_id(self.request.user))
        return qs if self.request.user.rol == RolUsuario.ADMINISTRADOR else qs.filter(activo=True)


@extend_schema(summary="Listar supervisores de terreno")
class SupervisorListView(generics.ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = SupervisorSerializer
    pagination_class = None

    def get_queryset(self):
        user = self.request.user
        qs = Supervisor.habilitados().select_related('usuario', 'empresa', 'area')
        if user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            qs = qs.filter(empresa_id=empresa_supervisor_id(user))
        empresa_id = self.request.query_params.get('empresa_id')
        if empresa_id:
            qs = qs.filter(empresa_id=empresa_id)
        return qs.order_by('usuario__nombre')


@extend_schema(summary="Listar y registrar contratos")
class ContratoListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated, SupervisorSoloLectura]
    pagination_class = None

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return ContratoDetailSerializer
        return ContratoListSerializer

    def get_queryset(self):
        user = self.request.user
        qs = Contrato.objects.select_related(
            'empresa'
        ).prefetch_related('ordenes_compra')

        if user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            qs = qs.filter(empresa_id=empresa_supervisor_id(user))

        empresa_id = self.request.query_params.get('empresa_id')
        if empresa_id:
            qs = qs.filter(empresa_id=empresa_id)

        empresa_rut = self.request.query_params.get('empresa') or self.request.query_params.get('empresa_rut')
        if empresa_rut:
            qs = qs.filter(empresa__rut=empresa_rut)

        vigente = self.request.query_params.get('vigente')
        if vigente is not None:
            hoy = timezone.localdate()
            if vigente.lower() in ['true', '1']:
                qs = qs.filter(activo=True, fecha_inicio__lte=hoy, fecha_termino__gte=hoy)
            elif vigente.lower() in ['false', '0']:
                qs = qs.filter(Q(activo=False) | Q(fecha_termino__lt=hoy) | Q(fecha_inicio__gt=hoy))

        return qs.order_by('-fecha_inicio')


@extend_schema(summary="Obtener o actualizar contrato por ID o código")
class ContratoDetailView(generics.RetrieveUpdateAPIView):
    permission_classes = [IsAuthenticated, SupervisorSoloLectura]
    serializer_class = ContratoDetailSerializer

    def get_queryset(self):
        user = self.request.user
        qs = Contrato.objects.select_related(
            'empresa'
        ).prefetch_related('ordenes_compra')
        if user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            return qs.filter(empresa_id=empresa_supervisor_id(user))
        return qs

    def get_object(self):
        identificador = self.kwargs.get('identificador')
        qs = self.get_queryset()
        if str(identificador).isdigit():
            return get_object_or_404(qs, pk=int(identificador))
        return get_object_or_404(qs, codigo__iexact=identificador)

    @transaction.atomic
    def perform_update(self, serializer):
        fecha_anterior = serializer.instance.fecha_termino
        contrato = serializer.save()
        if contrato.fecha_termino != fecha_anterior:
            notificar_actualizacion_contrato(contrato, fecha_anterior)


@extend_schema(summary="Listar y crear órdenes de compra para un contrato")
class OrdenCompraListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated, SupervisorSoloLectura]
    serializer_class = OrdenCompraSerializer
    pagination_class = None

    def get_contrato(self):
        identificador = self.kwargs.get('contrato_id') or self.kwargs.get('identificador')
        qs = Contrato.objects.all()
        if self.request.user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            qs = qs.filter(empresa_id=empresa_supervisor_id(self.request.user))
        if str(identificador).isdigit():
            return get_object_or_404(qs, pk=int(identificador))
        return get_object_or_404(qs, codigo__iexact=identificador)

    def get_queryset(self):
        contrato = self.get_contrato()
        return OrdenCompra.objects.filter(contrato=contrato).order_by('-fecha')

    def perform_create(self, serializer):
        contrato = self.get_contrato()
        serializer.save(contrato=contrato)


@extend_schema(summary="Actualizar estado o monto de orden de compra")
class OrdenCompraDetailView(generics.RetrieveUpdateAPIView):
    permission_classes = [IsAuthenticated, SupervisorSoloLectura]
    serializer_class = OrdenCompraSerializer

    def get_queryset(self):
        contrato_id = self.kwargs.get('contrato_id')
        qs = OrdenCompra.objects.filter(contrato_id=contrato_id)
        if self.request.user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            qs = qs.filter(contrato__empresa_id=empresa_supervisor_id(self.request.user))
        return qs
