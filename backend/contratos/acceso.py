from usuarios.acceso import empresa_supervisor_id
from usuarios.models import RolUsuario

from .models import Contrato


def contratos_visibles(usuario):
    qs = Contrato.objects.all()
    if not usuario.is_authenticated or not usuario.is_active:
        return qs.none()
    if usuario.rol == RolUsuario.SUPERVISOR_EMPRESA:
        empresa_id = empresa_supervisor_id(usuario)
        return qs.filter(empresa_id=empresa_id) if empresa_id else qs.none()
    return qs
