from django.contrib import admin

from .models import Contrato, Empresa, OrdenCompra, Supervisor


class OrdenCompraInline(admin.TabularInline):
    model = OrdenCompra
    extra = 1
    fields = ('codigo', 'monto', 'fecha', 'estado')


@admin.register(Empresa)
class EmpresaAdmin(admin.ModelAdmin):
    list_display = ('rut', 'nombre', 'email_contacto', 'telefono', 'activo')
    list_filter = ('activo',)
    search_fields = ('rut', 'nombre', 'email_contacto')


@admin.register(Supervisor)
class SupervisorAdmin(admin.ModelAdmin):
    list_display = ('get_nombre', 'get_email', 'empresa', 'area', 'telefono', 'activo')
    list_filter = ('empresa', 'area', 'activo')
    search_fields = ('usuario__nombre', 'usuario__email', 'empresa__nombre', 'telefono')

    @admin.display(description='Nombre')
    def get_nombre(self, obj):
        return obj.usuario.nombre

    @admin.display(description='Correo')
    def get_email(self, obj):
        return obj.usuario.email


@admin.register(Contrato)
class ContratoAdmin(admin.ModelAdmin):
    list_display = ('codigo', 'nombre', 'empresa', 'fecha_inicio', 'fecha_termino', 'dias_respuesta_ticket', 'activo')
    list_filter = ('empresa', 'activo')
    search_fields = ('codigo', 'nombre', 'empresa__nombre')
    inlines = [OrdenCompraInline]


@admin.register(OrdenCompra)
class OrdenCompraAdmin(admin.ModelAdmin):
    list_display = ('codigo', 'contrato', 'monto', 'fecha', 'estado')
    list_filter = ('estado', 'contrato__empresa')
    search_fields = ('codigo', 'contrato__codigo', 'contrato__nombre')

