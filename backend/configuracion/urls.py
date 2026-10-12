from django.urls import path
from .views import (
    AreaListView,
    PrioridadListView,
    FeriadoListView,
    ParametroSistemaListView,
)

urlpatterns = [
    path('areas/', AreaListView.as_view(), name='area-list'),
    path('prioridades/', PrioridadListView.as_view(), name='prioridad-list'),
    path('feriados/', FeriadoListView.as_view(), name='feriado-list'),
    path('parametros/', ParametroSistemaListView.as_view(), name='parametro-list'),
]

