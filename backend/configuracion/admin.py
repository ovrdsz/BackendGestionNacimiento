from django.contrib import admin

from .models import (
    Area,
    CorreoPendiente,
    ParametroSistema,
    Prioridad,
    DestinatarioNotificacion,
    RegistroConfiguracion,
)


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


@admin.register(DestinatarioNotificacion)
class DestinatarioNotificacionAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'correo', 'area', 'empresa', 'activo', 'created_at')
    list_filter = ('activo', 'area', 'empresa')
    search_fields = ('nombre', 'correo')


@admin.register(ParametroSistema)
class ParametroSistemaAdmin(admin.ModelAdmin):
    list_display = ('clave', 'valor', 'descripcion', 'updated_at')
    search_fields = ('clave', 'descripcion')


@admin.register(CorreoPendiente)
class CorreoPendienteAdmin(admin.ModelAdmin):
    list_display = ('asunto', 'creado_en', 'enviado_en', 'intentos', 'proximo_intento')
    list_filter = ('enviado_en', 'intentos')
    search_fields = ('asunto',)
    readonly_fields = (
        'destinatarios', 'asunto', 'cuerpo', 'titulo', 'copia_oculta',
        'creado_en', 'intentos', 'proximo_intento', 'enviado_en', 'ultimo_error',
    )


@admin.register(RegistroConfiguracion)
class RegistroConfiguracionAdmin(admin.ModelAdmin):
    list_display = ('clave', 'valor_anterior', 'valor_nuevo', 'usuario', 'created_at')
    list_filter = ('clave', 'created_at')
    search_fields = ('clave', 'valor_anterior', 'valor_nuevo')
    readonly_fields = ('clave', 'valor_anterior', 'valor_nuevo', 'usuario', 'created_at')
