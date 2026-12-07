from django.urls import path
from .views import (
    ContratoConfiguracionView,
    EmpresaListCreateView,
    EmpresaDetailView,
    SupervisorListView,
    ContratoListCreateView,
    ContratoDetailView,
    OrdenCompraListCreateView,
    OrdenCompraDetailView,
)

urlpatterns = [
    path('empresas/', EmpresaListCreateView.as_view(), name='empresa-list-create'),
    path('empresas/<int:pk>/', EmpresaDetailView.as_view(), name='empresa-detail'),
    path('supervisores/', SupervisorListView.as_view(), name='supervisor-list'),
    path('contratos/', ContratoListCreateView.as_view(), name='contrato-list-create'),
    path('contratos/configuracion/', ContratoConfiguracionView.as_view(), name='contrato-configuracion'),
    path('contratos/<str:identificador>/', ContratoDetailView.as_view(), name='contrato-detail'),
    path('contratos/<int:contrato_id>/ordenes-compra/', OrdenCompraListCreateView.as_view(), name='orden-compra-list-create'),
    path('contratos/<str:identificador>/ordenes-compra/', OrdenCompraListCreateView.as_view(), name='orden-compra-list-create-by-identificador'),
    path('contratos/<int:contrato_id>/ordenes-compra/<int:pk>/', OrdenCompraDetailView.as_view(), name='orden-compra-detail'),
]
