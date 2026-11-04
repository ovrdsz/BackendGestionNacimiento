from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from drf_spectacular.utils import extend_schema, OpenApiParameter, OpenApiTypes

from usuarios.models import RolUsuario
from .models import Empresa, Supervisor, Contrato, OrdenCompra
from .serializers import (
    EmpresaSerializer,
    SupervisorSerializer,
    ContratoListSerializer,
    ContratoDetailSerializer,
    OrdenCompraSerializer,
)


@extend_schema(summary="Listar y crear empresas contratistas")
class EmpresaListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = EmpresaSerializer
    pagination_class = None

    def get_queryset(self):
        user = self.request.user
        if user.rol == RolUsuario.SUPERVISOR_EMPRESA and user.empresa_asignada:
            return Empresa.objects.filter(pk=user.empresa_asignada.id)
        return Empresa.objects.filter(activo=True).order_by('nombre')


@extend_schema(summary="Detalle y edición de empresa")
class EmpresaDetailView(generics.RetrieveUpdateAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = EmpresaSerializer
    queryset = Empresa.objects.all()


@extend_schema(summary="Listar supervisores de terreno")
class SupervisorListView(generics.ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = SupervisorSerializer
    pagination_class = None

    def get_queryset(self):
        user = self.request.user
        qs = Supervisor.objects.select_related('usuario', 'empresa', 'area').filter(activo=True)
        if user.rol == RolUsuario.SUPERVISOR_EMPRESA and user.empresa_asignada:
            return qs.filter(empresa=user.empresa_asignada)
        empresa_id = self.request.query_params.get('empresa_id')
        if empresa_id:
            qs = qs.filter(empresa_id=empresa_id)
        return qs.order_by('usuario__nombre')


@extend_schema(summary="Listar y registrar contratos")
class ContratoListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated]
    pagination_class = None

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return ContratoDetailSerializer
        return ContratoListSerializer

    def get_queryset(self):
        user = self.request.user
        qs = Contrato.objects.select_related(
            'empresa', 'supervisor', 'supervisor__usuario'
        ).prefetch_related('ordenes_compra')

        if user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            # Los supervisores sólo deben ver los contratos a los cuales están asignados
            return qs.filter(supervisor__usuario=user).order_by('-fecha_inicio')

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
    permission_classes = [IsAuthenticated]
    serializer_class = ContratoDetailSerializer

    def get_queryset(self):
        user = self.request.user
        qs = Contrato.objects.select_related(
            'empresa', 'supervisor', 'supervisor__usuario'
        ).prefetch_related('ordenes_compra')
        if user.rol == RolUsuario.SUPERVISOR_EMPRESA:
            return qs.filter(supervisor__usuario=user)
        return qs

    def get_object(self):
        identificador = self.kwargs.get('identificador')
        qs = self.get_queryset()
        if str(identificador).isdigit():
            return get_object_or_404(qs, pk=int(identificador))
        return get_object_or_404(qs, codigo__iexact=identificador)


@extend_schema(summary="Listar y crear órdenes de compra para un contrato")
class OrdenCompraListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = OrdenCompraSerializer
    pagination_class = None

    def get_contrato(self):
        identificador = self.kwargs.get('contrato_id') or self.kwargs.get('identificador')
        if str(identificador).isdigit():
            return get_object_or_404(Contrato, pk=int(identificador))
        return get_object_or_404(Contrato, codigo__iexact=identificador)

    def get_queryset(self):
        contrato = self.get_contrato()
        return OrdenCompra.objects.filter(contrato=contrato).order_by('-fecha')

    def perform_create(self, serializer):
        contrato = self.get_contrato()
        serializer.save(contrato=contrato)


@extend_schema(summary="Actualizar estado o monto de orden de compra")
class OrdenCompraDetailView(generics.RetrieveUpdateAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = OrdenCompraSerializer

    def get_queryset(self):
        contrato_id = self.kwargs.get('contrato_id')
        return OrdenCompra.objects.filter(contrato_id=contrato_id)
