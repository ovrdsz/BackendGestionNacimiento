from .models import RolUsuario


def es_administrador(usuario):
    return getattr(usuario, 'rol', None) == RolUsuario.ADMINISTRADOR


def es_director(usuario):
    return getattr(usuario, 'rol', None) == RolUsuario.DIRECTOR


def puede_modificar_contratos(usuario):
    if not (
        usuario
        and getattr(usuario, 'is_authenticated', False)
        and getattr(usuario, 'is_active', False)
    ):
        return False
    if es_administrador(usuario) or es_director(usuario):
        return True
    return (
        getattr(usuario, 'rol', None) == RolUsuario.USUARIO_MUNICIPAL
        and bool(getattr(usuario, 'puede_modificar_contratos', False))
    )


def empresa_supervisor_id(usuario):
    if usuario.rol != RolUsuario.SUPERVISOR_EMPRESA or not usuario.is_active:
        return None
    perfil = usuario.supervisor_perfil
    return perfil.empresa_id if perfil and perfil.activo else None
