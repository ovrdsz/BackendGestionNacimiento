from django.contrib import admin

from .models import Area, Feriado, ParametroSistema, Prioridad, DestinatarioNotificacion


@admin.register(Area)
class AreaAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'activo', 'created_at')
    list_filter = ('activo',)
    search_fields = ('nombre', 'descripcion')


@admin.register(Prioridad)
class PrioridadAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'dias_habiles', 'orden', 'activo')
    list_filter = ('activo',)
    ordering = ('orden', 'dias_habiles')


@admin.register(Feriado)
class FeriadoAdmin(admin.ModelAdmin):
    list_display = ('fecha', 'descripcion')
    search_fields = ('descripcion',)
    ordering = ('fecha',)


@admin.register(DestinatarioNotificacion)
class DestinatarioNotificacionAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'correo', 'activo', 'created_at')
    list_filter = ('activo',)
    search_fields = ('nombre', 'correo')


@admin.register(ParametroSistema)
class ParametroSistemaAdmin(admin.ModelAdmin):
    list_display = ('clave', 'valor', 'descripcion', 'updated_at')
    search_fields = ('clave', 'descripcion')
