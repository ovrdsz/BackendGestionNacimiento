from django.contrib import admin
from usuarios.acceso import es_administrador
from .models import (
    Ticket,
    TicketParticipante,
    TicketActuacion,
    TicketAdjunto,
    TicketEnlaceConsulta,
    Notificacion,
)


class SoloAdministradorTicketsMixin:
    """Ser staff no amplía el acceso municipal a la administración técnica."""
    def has_module_permission(self, request):
        return es_administrador(request.user) and super().has_module_permission(request)

    def has_view_permission(self, request, obj=None):
        return es_administrador(request.user) and super().has_view_permission(request, obj)

    def has_add_permission(self, request):
        return es_administrador(request.user) and super().has_add_permission(request)

    def has_change_permission(self, request, obj=None):
        return es_administrador(request.user) and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return es_administrador(request.user) and super().has_delete_permission(request, obj)

class TicketParticipanteInline(admin.TabularInline):
    model = TicketParticipante
    extra = 0
    autocomplete_fields = ['usuario']


class TicketActuacionInline(admin.TabularInline):
    model = TicketActuacion
    extra = 0
    readonly_fields = ['created_at', 'usuario', 'tipo', 'ciclo', 'estado_anterior', 'estado_nuevo']
    can_delete = False


class TicketAdjuntoInline(admin.TabularInline):
    model = TicketAdjunto
    extra = 0
    readonly_fields = ['created_at', 'tamano_bytes']


@admin.register(Ticket)
class TicketAdmin(SoloAdministradorTicketsMixin, admin.ModelAdmin):
    exclude = ['supervisor']
    list_select_related = ('empresa', 'supervisor__usuario')
    list_display = [
        'codigo',
        'empresa',
        'area',
        'equipo_empresa',
        'prioridad',
        'estado',
        'fecha_observacion',
        'fecha_vencimiento',
        'fecha_creacion',
    ]
    list_filter = ['estado', 'prioridad', 'area', 'empresa', 'es_borrador']
    search_fields = ['codigo', 'descripcion', 'empresa__nombre', 'sector', 'direccion']
    readonly_fields = [
        'codigo',
        'numero',
        'anio',
        'fecha_creacion',
        'created_at',
        'updated_at',
        'equipo_empresa',
        'referencia_supervisor',
    ]
    inlines = [TicketParticipanteInline, TicketActuacionInline, TicketAdjuntoInline]
    date_hierarchy = 'fecha_creacion'

    @admin.display(description='Supervisores actuales de la empresa')
    def equipo_empresa(self, obj):
        return ', '.join(s.usuario.nombre for s in obj.empresa.supervisores_activos) if obj and obj.empresa_id else '—'

    @admin.display(description='Referencia individual histórica')
    def referencia_supervisor(self, obj):
        return obj.supervisor.usuario.nombre if obj and obj.supervisor_id else '—'


@admin.register(TicketActuacion)
class TicketActuacionAdmin(SoloAdministradorTicketsMixin, admin.ModelAdmin):
    list_display = [
        'ticket',
        'tipo',
        'usuario',
        'ciclo',
        'estado_anterior',
        'estado_nuevo',
        'created_at',
    ]
    list_filter = ['tipo', 'created_at']
    search_fields = ['ticket__codigo', 'contenido', 'usuario__nombre']
    readonly_fields = ['created_at']


@admin.register(TicketAdjunto)
class TicketAdjuntoAdmin(SoloAdministradorTicketsMixin, admin.ModelAdmin):
    list_display = [
        'ticket',
        'nombre_archivo',
        'tipo',
        'subido_por',
        'tamano_bytes',
        'created_at',
    ]
    list_filter = ['tipo', 'created_at']
    search_fields = ['ticket__codigo', 'nombre_archivo']
    readonly_fields = ['created_at']


@admin.register(TicketParticipante)
class TicketParticipanteAdmin(SoloAdministradorTicketsMixin, admin.ModelAdmin):
    list_display = ['ticket', 'usuario', 'rol', 'agregado_en']
    list_filter = ['rol']
    search_fields = ['ticket__codigo', 'usuario__nombre', 'usuario__email']


@admin.register(TicketEnlaceConsulta)
class TicketEnlaceConsultaAdmin(SoloAdministradorTicketsMixin, admin.ModelAdmin):
    list_display = ['ticket', 'token', 'creado_por', 'activo', 'expira_en', 'created_at']
    list_filter = ['activo', 'created_at']
    search_fields = ['ticket__codigo', 'token', 'creado_por__email']
    readonly_fields = ['token', 'created_at']


@admin.register(Notificacion)
class NotificacionAdmin(SoloAdministradorTicketsMixin, admin.ModelAdmin):
    list_display = ['usuario', 'ticket', 'tipo', 'leida', 'created_at']
    list_filter = ['tipo', 'leida', 'created_at']
    search_fields = ['usuario__email', 'ticket__codigo', 'texto']
    readonly_fields = ['created_at']



from .models import BorradorTicket, FotoBorrador, AdjuntoBorrador


class FotoBorradorInline(admin.TabularInline):
    model = FotoBorrador
    extra = 0


class AdjuntoBorradorInline(admin.TabularInline):
    model = AdjuntoBorrador
    extra = 0


@admin.register(BorradorTicket)
class BorradorTicketAdmin(SoloAdministradorTicketsMixin, admin.ModelAdmin):
    list_display = ['id', 'usuario', 'version', 'updated_at', 'created_at']
    search_fields = ['usuario__email', 'usuario__nombre']
    readonly_fields = ['id', 'created_at', 'updated_at']
    inlines = [FotoBorradorInline, AdjuntoBorradorInline]
