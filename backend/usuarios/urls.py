from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from contratos.views import EmpresaListCreateView, SupervisorListView
from .views import (
    ActivarCuentaView,
    InspectorListView,
    LoginView,
    LogoutView,
    MeView,
    RestablecerPasswordView,
    SolicitarRecuperacionView,
)

urlpatterns = [
    path('auth/login/', LoginView.as_view(), name='auth_login'),
    path('auth/refresh/', TokenRefreshView.as_view(), name='auth_refresh'),
    path('auth/me/', MeView.as_view(), name='auth_me'),
    path('auth/logout/', LogoutView.as_view(), name='auth_logout'),
    path('auth/invitacion/<str:uidb64>/<str:token>/', ActivarCuentaView.as_view(), name='auth_invitacion'),
    path('auth/recuperar/', SolicitarRecuperacionView.as_view(), name='auth_recuperar_solicitar'),
    path('auth/recuperar/<str:uidb64>/<str:token>/', RestablecerPasswordView.as_view(), name='auth_recuperar'),
    # Alias consumidos por el frontend:
    path('auth/empresas/', EmpresaListCreateView.as_view(), name='auth_empresas'),
    path('auth/supervisores/', SupervisorListView.as_view(), name='auth_supervisores'),
    path('auth/inspectores/', InspectorListView.as_view(), name='auth_inspectores'),
]
