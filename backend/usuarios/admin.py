from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import Usuario
from .permisos import SoloAdministradorMixin


@admin.register(Usuario)
class UsuarioAdmin(SoloAdministradorMixin, BaseUserAdmin):
    list_display = ('email', 'nombre', 'rut', 'rol', 'area', 'puede_dar_conformidad', 'puede_reabrir', 'is_active')
    list_filter = ('rol', 'area', 'puede_dar_conformidad', 'puede_reabrir', 'is_active')
    list_select_related = ('area',)
    filter_horizontal = ('areas',)
    search_fields = ('email', 'nombre', 'rut')
    ordering = ('nombre',)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == 'area':
            kwargs['help_text'] = 'Dirección o unidad municipal. Obligatoria para directores y usuarios municipales.'
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    fieldsets = (
        (None, {'fields': ('email', 'password')}),
        ('Información Personal', {'fields': ('nombre', 'rut')}),
        ('Rol y Atribuciones', {'fields': ('rol', 'area', 'areas', 'puede_dar_conformidad', 'puede_reabrir')}),
        ('Permisos y Estado', {'fields': ('is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions')}),
        ('Fechas', {'fields': ('last_login', 'created_at', 'updated_at')}),
    )

    readonly_fields = ('created_at', 'updated_at', 'last_login')

    add_fieldsets = (
        (
            None,
            {
                'classes': ('wide',),
                'fields': ('email', 'nombre', 'rut', 'rol', 'area', 'areas', 'password', 'puede_dar_conformidad', 'puede_reabrir'),
            },
        ),
    )

