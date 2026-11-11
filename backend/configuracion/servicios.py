from usuarios.acceso import es_administrador
from .models import ParametroSistema


def valor_parametro(clave):
    return ParametroSistema.objects.filter(clave=clave).values_list('valor', flat=True).first()


def parametro_entero(clave, defecto, minimo=1, maximo=365):
    try:
        valor = int(valor_parametro(clave))
    except (TypeError, ValueError):
        return defecto
    return min(max(valor, minimo), maximo)


def parametro_booleano(clave, defecto=False):
    valor = valor_parametro(clave)
    if valor is None:
        return defecto
    return valor.strip().lower() in ('true', '1', 'si', 'yes')


def guardar_parametro(clave, valor, descripcion):
    ParametroSistema.objects.update_or_create(
        clave=clave,
        defaults={'valor': str(valor), 'descripcion': descripcion},
    )


def modificacion_fecha_habilitada():
    valor = valor_parametro('permitir_modificar_fecha')
    return bool(valor and valor.strip().lower() in ('true', '1', 'si', 'yes'))


def puede_modificar_fecha_observacion(usuario):
    return bool(usuario and es_administrador(usuario) and modificacion_fecha_habilitada())


def dias_anticipacion_contrato():
    return parametro_entero('DIAS_ANTICIPACION_CONTRATO', 30)


def repetir_avisos_contrato():
    return parametro_booleano('REPETIR_AVISOS_CONTRATO', False)


def frecuencia_avisos_contrato_dias():
    return parametro_entero('FRECUENCIA_AVISOS_CONTRATO_DIAS', 5)
