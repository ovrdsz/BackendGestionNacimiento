from .models import RolUsuario


def es_administrador(usuario):
    return getattr(usuario, 'rol', None) == RolUsuario.ADMINISTRADOR


def es_director(usuario):
    return getattr(usuario, 'rol', None) == RolUsuario.DIRECTOR


def empresa_supervisor_id(usuario):
    if usuario.rol != RolUsuario.SUPERVISOR_EMPRESA or not usuario.is_active:
        return None
    perfil = usuario.supervisor_perfil
    return perfil.empresa_id if perfil and perfil.activo else None
