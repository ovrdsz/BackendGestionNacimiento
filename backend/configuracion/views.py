from rest_framework import generics
from rest_framework.permissions import IsAuthenticated
from drf_spectacular.utils import extend_schema

from .models import Area, Prioridad, Feriado, ParametroSistema
from .serializers import (
    AreaSerializer,
    PrioridadSerializer,
    FeriadoSerializer,
    ParametroSistemaSerializer,
)


@extend_schema(summary="Listar áreas municipales")
class AreaListView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = AreaSerializer
    pagination_class = None

    def get_queryset(self):
        return Area.objects.filter(activo=True).order_by('nombre')


@extend_schema(summary="Listar prioridades del sistema")
class PrioridadListView(generics.ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = PrioridadSerializer
    pagination_class = None

    def get_queryset(self):
        return Prioridad.objects.filter(activo=True).order_by('orden')


@extend_schema(summary="Listar feriados legales")
class FeriadoListView(generics.ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = FeriadoSerializer
    pagination_class = None

    def get_queryset(self):
        return Feriado.objects.all().order_by('fecha')


@extend_schema(summary="Listar y actualizar parámetros del sistema")
class ParametroSistemaListView(generics.ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = ParametroSistemaSerializer
    pagination_class = None

    def get_queryset(self):
        return ParametroSistema.objects.all().order_by('clave')

