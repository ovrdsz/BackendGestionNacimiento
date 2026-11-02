from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from contratos.views import EmpresaListCreateView, SupervisorListView
from .views import LoginView, LogoutView, MeView

urlpatterns = [
    path('auth/login/', LoginView.as_view(), name='auth_login'),
    path('auth/refresh/', TokenRefreshView.as_view(), name='auth_refresh'),
    path('auth/me/', MeView.as_view(), name='auth_me'),
    path('auth/logout/', LogoutView.as_view(), name='auth_logout'),
    # Alias consumidos por el frontend:
    path('auth/empresas/', EmpresaListCreateView.as_view(), name='auth_empresas'),
    path('auth/supervisores/', SupervisorListView.as_view(), name='auth_supervisores'),
]
