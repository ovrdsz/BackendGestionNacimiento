from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)

api_urlpatterns = [
    path('', include('usuarios.urls')),
    path('', include('configuracion.urls')),
    path('', include('contratos.urls')),
    path('', include('tickets.urls')),
]

urlpatterns = [
    # Panel de administración de Django
    path('admin/', admin.site.urls),

    # Documentación interactiva OpenAPI 3 / Swagger
    path('api/schema/', SpectacularAPIView.as_view(), name='schema'),
    path('api/docs/', SpectacularSwaggerView.as_view(url_name='schema'), name='swagger-ui'),
    path('api/redoc/', SpectacularRedocView.as_view(url_name='schema'), name='redoc'),

    # Rutas de API REST (compatibles con /api/ y con versionado /api/v1/)
    path('api/', include(api_urlpatterns)),
    path('api/v1/', include(api_urlpatterns)),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
