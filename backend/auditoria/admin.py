from django.contrib import admin

from .models import RegistroAuditoria


@admin.register(RegistroAuditoria)
class RegistroAuditoriaAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'usuario_nombre', 'accion', 'entidad', 'entidad_id')
    list_filter = ('accion', 'entidad')
    search_fields = ('usuario_nombre', 'entidad_id', 'detalle')
    readonly_fields = [campo.name for campo in RegistroAuditoria._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
