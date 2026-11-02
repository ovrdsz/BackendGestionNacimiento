from django.contrib import admin
from .models import (
    Ticket,
    TicketParticipante,
    TicketActuacion,
    TicketAdjunto,
    TicketEnlaceConsulta,
    Notificacion,
)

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
class TicketAdmin(admin.ModelAdmin):
    list_display = [
        'codigo',
        'empresa',
        'area',
        'supervisor',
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
    ]
    inlines = [TicketParticipanteInline, TicketActuacionInline, TicketAdjuntoInline]
    date_hierarchy = 'fecha_creacion'


@admin.register(TicketActuacion)
class TicketActuacionAdmin(admin.ModelAdmin):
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
class TicketAdjuntoAdmin(admin.ModelAdmin):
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
class TicketParticipanteAdmin(admin.ModelAdmin):
    list_display = ['ticket', 'usuario', 'rol', 'agregado_en']
    list_filter = ['rol']
    search_fields = ['ticket__codigo', 'usuario__nombre', 'usuario__email']


@admin.register(TicketEnlaceConsulta)
class TicketEnlaceConsultaAdmin(admin.ModelAdmin):
    list_display = ['ticket', 'token', 'creado_por', 'activo', 'expira_en', 'created_at']
    list_filter = ['activo', 'created_at']
    search_fields = ['ticket__codigo', 'token', 'creado_por__email']
    readonly_fields = ['token', 'created_at']


@admin.register(Notificacion)
class NotificacionAdmin(admin.ModelAdmin):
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
class BorradorTicketAdmin(admin.ModelAdmin):
    list_display = ['id', 'usuario', 'version', 'updated_at', 'created_at']
    search_fields = ['usuario__email', 'usuario__nombre']
    readonly_fields = ['id', 'created_at', 'updated_at']
    inlines = [FotoBorradorInline, AdjuntoBorradorInline]
