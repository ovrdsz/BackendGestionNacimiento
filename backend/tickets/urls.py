from django.urls import path
from .views import (
    TicketListCreateView,
    TicketDetailView,
    TicketActuacionesView,
    ConformidadTicketView,
    CerrarTicketView,
    ReabrirTicketView,
    ActuacionesRecientesListView,
    GenerarEnlaceConsultaView,
    ConsultaPublicaTicketView,
    NotificacionesListView,
    MarcarNotificacionesLeidasView,
)
from .dashboard_views import (
    DashboardView,
    ReporteTicketsPDFView,
    TicketTimelinePDFView,
)

urlpatterns = [
    # Dashboard y Reportes
    path('dashboard/', DashboardView.as_view(), name='dashboard'),
    path('reportes/tickets.pdf', ReporteTicketsPDFView.as_view(), name='reporte-tickets-pdf'),
    path('reports/tickets.pdf', ReporteTicketsPDFView.as_view(), name='reports-tickets-pdf-alias'),
    path('tickets/<str:codigo>/timeline.pdf', TicketTimelinePDFView.as_view(), name='ticket-timeline-pdf'),

    # Consulta Externa y Enlaces Públicos
    path('tickets/<str:codigo>/enlace-consulta/', GenerarEnlaceConsultaView.as_view(), name='generar-enlace-consulta'),
    path('tickets/<str:codigo>/public-links/', GenerarEnlaceConsultaView.as_view(), name='public-links-alias'),
    path('consulta/<str:token>/', ConsultaPublicaTicketView.as_view(), name='consulta-publica-token'),
    path('public/tickets/<str:token>/', ConsultaPublicaTicketView.as_view(), name='public-tickets-alias'),

    # Notificaciones del Usuario
    path('notificaciones/', NotificacionesListView.as_view(), name='notificaciones-list'),
    path('notificaciones/marcar-leidas/', MarcarNotificacionesLeidasView.as_view(), name='notificaciones-marcar-leidas'),

    # Tickets y Actuaciones
    path('tickets/', TicketListCreateView.as_view(), name='ticket-list-create'),
    path('tickets/<str:codigo>/', TicketDetailView.as_view(), name='ticket-detail'),
    path('tickets/<str:codigo>/actuaciones/', TicketActuacionesView.as_view(), name='ticket-actuaciones'),
    path('tickets/<str:codigo>/conformidad/', ConformidadTicketView.as_view(), name='ticket-conformidad'),
    path('tickets/<str:codigo>/conformity/', ConformidadTicketView.as_view(), name='ticket-conformity-alias'),
    path('tickets/<str:codigo>/cerrar/', CerrarTicketView.as_view(), name='ticket-cerrar'),
    path('tickets/<str:codigo>/close/', CerrarTicketView.as_view(), name='ticket-close-alias'),
    path('tickets/<str:codigo>/reabrir/', ReabrirTicketView.as_view(), name='ticket-reabrir'),
    path('tickets/<str:codigo>/reopen/', ReabrirTicketView.as_view(), name='ticket-reopen-alias'),
    path('actuaciones/', ActuacionesRecientesListView.as_view(), name='actuaciones-recientes'),
]
