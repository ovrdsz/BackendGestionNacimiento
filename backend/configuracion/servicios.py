from usuarios.acceso import es_administrador
from .models import ParametroSistema


def modificacion_fecha_habilitada():
    valor = ParametroSistema.objects.filter(clave='permitir_modificar_fecha').values_list('valor', flat=True).first()
    return bool(valor and valor.strip().lower() in ('true', '1', 'si', 'yes'))


def puede_modificar_fecha_observacion(usuario):
    return bool(usuario and es_administrador(usuario) and modificacion_fecha_habilitada())
