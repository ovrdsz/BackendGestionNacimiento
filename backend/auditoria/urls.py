from django.urls import path

from .views import AuditoriaExportView, AuditoriaListView

urlpatterns = [
    path('auditoria/', AuditoriaListView.as_view(), name='auditoria-list'),
    path('auditoria/exportar/', AuditoriaExportView.as_view(), name='auditoria-exportar'),
]
