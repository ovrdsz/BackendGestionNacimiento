from django.urls import path
from .views import (
    ConfiguracionSistemaView,
    AreaListView,
    AreaDetailView,
    PrioridadListView,
    PrioridadDetailView,
    FeriadoListView,
    FeriadoDetailView,
    DestinatarioNotificacionListView,
    DestinatarioNotificacionDetailView,
    ParametroSistemaListView,
    AdminEmpresasListView,
    AdminEmpresaDetailView,
    AdminUsuariosListView,
    AdminUsuarioDetailView,
)

urlpatterns = [
    # Configuración de sistema:
    path('configuracion/', ConfiguracionSistemaView.as_view(), name='configuracion-sistema'),
    path('parametros/', ParametroSistemaListView.as_view(), name='parametro-list'),

    # Áreas:
    path('areas/', AreaListView.as_view(), name='area-list'),
    path('areas/<int:pk>/', AreaDetailView.as_view(), name='area-detail'),
    path('configuracion/areas/', AreaListView.as_view(), name='config-area-list'),
    path('configuracion/areas/<int:pk>/', AreaDetailView.as_view(), name='config-area-detail'),

    # Prioridades:
    path('prioridades/', PrioridadListView.as_view(), name='prioridad-list'),
    path('prioridades/<int:pk>/', PrioridadDetailView.as_view(), name='prioridad-detail'),
    path('configuracion/prioridades/', PrioridadListView.as_view(), name='config-prioridad-list'),
    path('configuracion/prioridades/<int:pk>/', PrioridadDetailView.as_view(), name='config-prioridad-detail'),

    # Feriados:
    path('feriados/', FeriadoListView.as_view(), name='feriado-list'),
    path('feriados/<int:pk>/', FeriadoDetailView.as_view(), name='feriado-detail'),
    path('configuracion/feriados/', FeriadoListView.as_view(), name='config-feriado-list'),
    path('configuracion/feriados/<int:pk>/', FeriadoDetailView.as_view(), name='config-feriado-detail'),

    # Destinatarios de notificación:
    path('configuracion/destinatarios/', DestinatarioNotificacionListView.as_view(), name='config-destinatarios-list'),
    path('configuracion/destinatarios/<int:pk>/', DestinatarioNotificacionDetailView.as_view(), name='config-destinatarios-detail'),

    # Administración Panel Frontend:
    path('configuracion/admin/empresas/', AdminEmpresasListView.as_view(), name='config-admin-empresas-list'),
    path('configuracion/admin/empresas/<str:pk>/', AdminEmpresaDetailView.as_view(), name='config-admin-empresas-detail'),
    path('configuracion/admin/usuarios/', AdminUsuariosListView.as_view(), name='config-admin-usuarios-list'),
    path('configuracion/admin/usuarios/<int:pk>/', AdminUsuarioDetailView.as_view(), name='config-admin-usuarios-detail'),
]
