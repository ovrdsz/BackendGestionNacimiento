from rest_framework.permissions import BasePermission, SAFE_METHODS

from .acceso import es_administrador, es_director


class EsAdministradorMunicipal(BasePermission):
    def has_permission(self, request, view):
        usuario = request.user
        return bool(usuario and usuario.is_authenticated and usuario.is_active and es_administrador(usuario))


class EsAdministradorODirector(BasePermission):
    def has_permission(self, request, view):
        usuario = request.user
        return bool(
            usuario
            and usuario.is_authenticated
            and usuario.is_active
            and (es_administrador(usuario) or es_director(usuario))
        )


class LecturaAutenticadaOAdministrador(EsAdministradorMunicipal):
    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return bool(request.user and request.user.is_authenticated and request.user.is_active)
        return super().has_permission(request, view)


class SoloAdministradorMixin:
    """El panel técnico respeta el rol, además de los permisos de Django."""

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
