from usuarios.acceso import es_administrador
from .models import ParametroSistema, RegistroConfiguracion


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


def guardar_parametro(clave, valor, descripcion, usuario=None):
    anterior = valor_parametro(clave)
    ParametroSistema.objects.update_or_create(
        clave=clave,
        defaults={'valor': str(valor), 'descripcion': descripcion},
    )
    if anterior is None or str(anterior) != str(valor):
        RegistroConfiguracion.objects.create(
            clave=clave,
            valor_anterior='' if anterior is None else str(anterior),
            valor_nuevo=str(valor),
            usuario=usuario,
        )


def minutos_edicion_ticket():
    return parametro_entero('MINUTOS_EDICION_TICKET', 30, minimo=1, maximo=30)


def modificacion_fecha_habilitada():
    valor = valor_parametro('permitir_modificar_fecha')
    return bool(valor and valor.strip().lower() in ('true', '1', 'si', 'yes'))


def puede_modificar_fecha_observacion(usuario):
    return bool(usuario and es_administrador(usuario) and modificacion_fecha_habilitada())


def codigo_contrato_automatico():
    return parametro_booleano('CODIGO_CONTRATO_AUTOMATICO', False)


def plantilla_codigo_contrato():
    return valor_parametro('PLANTILLA_CODIGO_CONTRATO') or 'CT-{YYYY}-{SEQ:3}'


def dias_anticipacion_contrato():
    return parametro_entero('DIAS_ANTICIPACION_CONTRATO', 30)


def repetir_avisos_contrato():
    return parametro_booleano('REPETIR_AVISOS_CONTRATO', False)


def frecuencia_avisos_contrato_dias():
    return parametro_entero('FRECUENCIA_AVISOS_CONTRATO_DIAS', 5)


def dias_anticipacion_ticket():
    return parametro_entero('DIAS_ANTICIPACION_TICKET', 2)


def repetir_avisos_ticket():
    return parametro_booleano('REPETIR_AVISOS_TICKET', True)


def frecuencia_avisos_ticket_dias():
    # clave heredada de la versión anterior del proyecto
    return parametro_entero('FRECUENCIA_RECORDATORIO_DIAS', 1)


def dias_plazo_mayor():
    """Plazo más largo configurado entre las prioridades activas."""
    from .models import Prioridad

    return (
        Prioridad.objects.filter(activo=True)
        .order_by('-dias_habiles')
        .values_list('dias_habiles', flat=True)
        .first()
        or 1
    )


def dias_maximos_postergacion():
    """Tope de días hábiles que el admin permite postergar un ticket."""
    maximo = dias_plazo_mayor()
    return parametro_entero(
        'DIAS_MAXIMOS_POSTERGACION',
        maximo,
        minimo=1,
        maximo=maximo,
    )
