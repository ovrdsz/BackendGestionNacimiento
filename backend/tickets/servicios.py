import secrets
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Optional, List
from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone
from rest_framework.exceptions import ValidationError, PermissionDenied

from backend.correo import enviar_correo
from configuracion.models import Prioridad, Area, DestinatarioNotificacion
from configuracion.servicios import (
    dias_maximos_postergacion,
    puede_modificar_fecha_observacion,
)
from contratos.models import Empresa, Supervisor, Contrato
from usuarios.models import Usuario, RolUsuario
from .models import (
    Ticket,
    TicketActuacion,
    TicketAdjunto,
    TicketParticipante,
    TicketEnlaceConsulta,
    Notificacion,
    EstadoTicket,
    TipoActuacion,
    TipoAdjunto,
    RolParticipante,
)
from .acceso import (
    validar_area_creacion, validar_participacion, validar_generacion_enlace,
    validar_responsable_ticket, puede_editar_ticket, puede_recibir_notificacion,
    puede_gestionar_ticket, puede_reabrir_ticket,
)
from .archivos import clasificar_archivo, validar_archivos_adjuntos

MAX_TEXTO_LARGO = 2000

TITULOS_EVENTO = {
    TipoActuacion.CREACION: 'Nuevo ticket creado',
    TipoActuacion.COMENTARIO: 'Nuevo comentario',
    TipoActuacion.OBSERVACION: 'Nueva observación adicional',
    TipoActuacion.RESPUESTA_EMPRESA: 'Respuesta de la empresa',
    TipoActuacion.SOLICITUD_SUBSANACION: 'Solicitud de nueva subsanación',
    TipoActuacion.NOTIFICACION: 'Notificación del ticket',
    TipoActuacion.RECORDATORIO: 'Recordatorio de vencimiento',
    TipoActuacion.CAMBIO_ESTADO: 'Cambio de estado del ticket',
    TipoActuacion.VENCIMIENTO: 'Plazo de respuesta vencido',
    TipoActuacion.CONFORMIDAD: 'Declaración de conformidad',
    TipoActuacion.CIERRE: 'Ticket cerrado',
    TipoActuacion.REAPERTURA: 'Ticket reabierto',
    TipoActuacion.EDICION: 'Ticket editado',
}


def hoy_en_chile() -> date:
    """Retorna la fecha actual en la zona horaria del sistema (America/Santiago)."""
    return timezone.localdate()


def tipo_adjunto_por_archivo(archivo) -> str:
    """Distingue fotografías de antecedentes validando extensión y firma."""
    return clasificar_archivo(archivo)


def _dias_habiles_entre(inicio: date, fin: date) -> int:
    if not inicio or not fin or fin <= inicio:
        return 0
    total = 0
    cursor = inicio
    while cursor < fin:
        cursor += timedelta(days=1)
        if cursor.weekday() < 5:
            total += 1
    return total


def calcular_fecha_vencimiento(fecha_inicio: date, dias_habiles: int) -> date:
    """
    Calcula la fecha de vencimiento sumando días hábiles a la fecha_inicio.
    Excluye sábados y domingos.
    """
    if dias_habiles <= 0:
        return fecha_inicio

    fecha_cursor = fecha_inicio
    dias_restantes = dias_habiles

    while dias_restantes > 0:
        fecha_cursor += timedelta(days=1)
        # 5 = Sábado, 6 = Domingo
        if fecha_cursor.weekday() < 5:
            dias_restantes -= 1

    return fecha_cursor


def contar_dias_habiles(desde: date, hasta: date) -> int:
    """
    Cuenta días hábiles estrictos entre dos fechas (exclusivo inicio, inclusivo fin).
    """
    if desde >= hasta:
        return 0

    dias = 0
    cursor = desde
    while cursor < hasta:
        cursor += timedelta(days=1)
        if cursor.weekday() < 5:
            dias += 1

    return dias


def calcular_dias_restantes(fecha_vencimiento: date, base: Optional[date] = None) -> int:
    """
    Calcula los días hábiles restantes hasta la fecha de vencimiento.
    Retorna positivo si vence a futuro, 0 si vence hoy, negativo si ya venció.
    """
    if base is None:
        base = hoy_en_chile()

    if fecha_vencimiento == base:
        return 0
    elif fecha_vencimiento > base:
        return contar_dias_habiles(base, fecha_vencimiento)
    else:
        return -contar_dias_habiles(fecha_vencimiento, base)


def _normalizar_dias_postergacion(valor) -> Optional[int]:
    """Valida el plazo extra que se otorga al solicitar nueva subsanación."""
    if valor in (None, ''):
        return None
    try:
        dias = int(valor)
    except (TypeError, ValueError):
        raise ValidationError({
            'dias_postergacion': 'El plazo debe ser un número entero de días hábiles.'
        })
    maximo = dias_maximos_postergacion()
    if dias < 1 or dias > maximo:
        raise ValidationError({
            'dias_postergacion': f'El plazo debe estar entre 1 y {maximo} días hábiles.'
        })
    return dias


@transaction.atomic
def generar_codigo_ticket(anio: Optional[int] = None) -> tuple[str, int, int]:
    """
    Genera el siguiente correlativo anual de ticket de forma segura con lock.
    Retorna (codigo, numero, anio). Ejemplo: ('FIS-2026-0001', 1, 2026).
    """
    if anio is None:
        anio = hoy_en_chile().year

    # Bloquea el último ticket del año para correlativo atómico
    ultimo = (
        Ticket.objects.select_for_update()
        .filter(anio=anio)
        .order_by('-numero')
        .first()
    )

    numero = (ultimo.numero + 1) if ultimo else 1
    codigo = f"FIS-{anio}-{numero:04d}"
    return codigo, numero, anio


def validar_transicion_estado(
    ticket: Ticket,
    nuevo_estado: str,
    usuario: Usuario,
    tipo_actuacion: str
) -> None:
    """
    Valida las reglas de negocio y permisos para cambiar el estado de un ticket.
    """
    estado_actual = ticket.estado
    es_empresa = usuario.rol == RolUsuario.SUPERVISOR_EMPRESA

    # 1. Regla de oro: Supervisor de contratista NUNCA puede dar conformidad ni cerrar
    if es_empresa:
        if tipo_actuacion in (TipoActuacion.CONFORMIDAD, TipoActuacion.CIERRE):
            raise PermissionDenied("Los supervisores de empresa no pueden cerrar ni visar conformidad de tickets.")
        if nuevo_estado not in [EstadoTicket.RESPONDIDO, estado_actual]:
            raise PermissionDenied(f"Un supervisor de empresa solo puede transicionar al estado {EstadoTicket.RESPONDIDO}.")

    # 2. Conformidad: solo sobre una respuesta de empresa pendiente de revisión.
    if tipo_actuacion == TipoActuacion.CONFORMIDAD:
        if not puede_gestionar_ticket(usuario, ticket):
            raise PermissionDenied("El usuario no tiene la facultad requerida para otorgar conformidad técnica.")
        if estado_actual != EstadoTicket.RESPONDIDO:
            raise ValidationError(f"No se puede otorgar conformidad a un ticket en estado {estado_actual}.")

    # 3. Cierre
    if tipo_actuacion == TipoActuacion.CIERRE:
        if not puede_gestionar_ticket(usuario, ticket):
            raise PermissionDenied("El usuario no tiene la facultad para cerrar tickets.")
        if estado_actual != EstadoTicket.SUBSANADO_CONFORME or not ticket.fecha_subsanado:
            raise ValidationError("El ticket debe contar con conformidad técnica antes de ser cerrado.")

    # 4. Reapertura
    if tipo_actuacion == TipoActuacion.REAPERTURA:
        if not puede_reabrir_ticket(usuario, ticket):
            raise PermissionDenied("El usuario no tiene la facultad habilitada para reabrir tickets cerrados.")
        if estado_actual != EstadoTicket.CERRADO:
            raise ValidationError('Solo se puede reabrir un ticket cerrado.')

    if tipo_actuacion == TipoActuacion.RESPUESTA_EMPRESA:
        if not es_empresa:
            raise PermissionDenied('La respuesta de empresa corresponde a sus supervisores.')
        if estado_actual in (EstadoTicket.SUBSANADO_CONFORME, EstadoTicket.CERRADO):
            raise ValidationError('El ticket debe reabrirse antes de recibir otra respuesta de empresa.')

    # 5. Solicitud de nueva subsanación directa (desde respuesta o vencido)
    if tipo_actuacion == TipoActuacion.SOLICITUD_SUBSANACION:
        if es_empresa:
            raise PermissionDenied("Solo el personal municipal puede rechazar y solicitar nueva subsanación.")
        if estado_actual not in [
            EstadoTicket.RESPONDIDO, EstadoTicket.VENCIDO, EstadoTicket.SUBSANADO_CONFORME,
        ]:
            raise ValidationError(f"No se puede solicitar nueva subsanación si el ticket está en estado {estado_actual}.")

    # 6. Comentarios y observaciones no revierten ni modifican estados; tras la
    # conformidad o el cierre solo corresponde reabrir.
    if tipo_actuacion in (TipoActuacion.COMENTARIO, TipoActuacion.OBSERVACION) and estado_actual in (
        EstadoTicket.SUBSANADO_CONFORME, EstadoTicket.CERRADO,
    ):
        raise ValidationError('El ticket debe reabrirse antes de registrar nuevas actuaciones.')


@transaction.atomic
def crear_ticket_servicio(
    creador: Usuario,
    empresa: Empresa,
    area: Area,
    prioridad: Prioridad,
    descripcion: str,
    fecha_observacion: date,
    supervisor: Optional[Supervisor] = None,
    responsable: Optional[Usuario] = None,
    contrato: Optional[Contrato] = None,
    es_borrador: bool = False,
    direccion: str = "",
    sector: str = "",
    referencia_ubicacion: str = "",
    latitud: Optional[float] = None,
    longitud: Optional[float] = None,
    origen_ubicacion: str = "manual",
    archivos_adjuntos: Optional[List] = None,
) -> Ticket:
    """
    Crea un nuevo ticket con correlativo, calcula su vencimiento y registra la primera actuación.
    """
    if len(descripcion or '') > MAX_TEXTO_LARGO:
        raise ValidationError({
            'descripcion': f'La descripción no puede superar los {MAX_TEXTO_LARGO} caracteres.'
        })
    validar_archivos_adjuntos(archivos_adjuntos)
    validar_area_creacion(creador, area)
    if creador.rol == RolUsuario.USUARIO_MUNICIPAL:
        responsable = creador
    else:
        validar_responsable_ticket(responsable, area)
        responsable = responsable or creador
    if not es_borrador and not empresa.supervisores_activos.exists():
        raise ValidationError({'detail': Empresa.MENSAJE_SIN_SUPERVISORES})
    if supervisor and supervisor.empresa_id != empresa.pk:
        raise ValidationError({'supervisor_rut': 'El supervisor de referencia debe pertenecer a la empresa.'})
    anio_obs = fecha_observacion.year if fecha_observacion else hoy_en_chile().year
    codigo, numero, anio = generar_codigo_ticket(anio=anio_obs)

    plazo_dias = prioridad.dias_habiles
    fecha_vencimiento = calcular_fecha_vencimiento(fecha_observacion, plazo_dias)

    ticket = Ticket.objects.create(
        codigo=codigo,
        numero=numero,
        anio=anio,
        empresa=empresa,
        area=area,
        supervisor=supervisor,
        contrato=contrato,
        prioridad=prioridad,
        creado_por=creador,
        responsable=responsable,
        estado=EstadoTicket.ABIERTO,
        es_borrador=es_borrador,
        descripcion=descripcion,
        fecha_observacion=fecha_observacion,
        plazo_dias_habiles=plazo_dias,
        fecha_vencimiento=fecha_vencimiento,
        origen_ubicacion=origen_ubicacion,
        direccion=direccion,
        sector=sector,
        referencia_ubicacion=referencia_ubicacion,
        latitud=latitud,
        longitud=longitud,
    )

    # Registrar creador como participante
    TicketParticipante.objects.create(
        ticket=ticket,
        usuario=creador,
        rol=RolParticipante.CREADOR,
    )

    if responsable and responsable != creador:
        TicketParticipante.objects.get_or_create(
            ticket=ticket,
            usuario=responsable,
            defaults={'rol': RolParticipante.MUNICIPAL},
        )

    # Registrar supervisor de empresa si tiene usuario
    if supervisor and supervisor.usuario and supervisor.usuario != creador:
        TicketParticipante.objects.get_or_create(
            ticket=ticket,
            usuario=supervisor.usuario,
            defaults={'rol': RolParticipante.SUPERVISOR},
        )

    # Registrar actuación inicial de creación
    actuacion_inicial = TicketActuacion.objects.create(
        ticket=ticket,
        usuario=creador,
        tipo=TipoActuacion.CREACION,
        ciclo=1,
        contenido=descripcion,
        estado_anterior="",
        estado_nuevo=EstadoTicket.ABIERTO,
    )

    # Guardar adjuntos iniciales vinculados
    if archivos_adjuntos:
        for idx, adjunto_file in enumerate(archivos_adjuntos):
            TicketAdjunto.objects.create(
                ticket=ticket,
                actuacion=actuacion_inicial,
                subido_por=creador,
                tipo=tipo_adjunto_por_archivo(adjunto_file),
                nombre_archivo=getattr(adjunto_file, 'name', f"evidencia_{idx+1}.jpg"),
                archivo=adjunto_file,
                mime_type=getattr(adjunto_file, 'content_type', 'image/jpeg'),
                tamano_bytes=getattr(adjunto_file, 'size', None),
                orden=idx,
            )

    if not es_borrador:
        notificar_evento_servicio(
            ticket=ticket,
            tipo=TipoActuacion.CREACION,
            texto=f"Nueva observación emitida: {descripcion[:100]}",
            actor=creador,
        )

    return ticket


def _parsear_fecha_observacion(valor) -> date:
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    texto = str(valor or '').strip()
    if not texto:
        raise ValidationError({'fecha_observacion': 'Indica la fecha de la observación.'})
    try:
        return date.fromisoformat(texto[:10])
    except ValueError:
        raise ValidationError({'fecha_observacion': 'La fecha de la observación no es válida.'})


def _texto_coordenadas(latitud, longitud) -> str:
    if latitud is None and longitud is None:
        return ''

    def normalizar(valor):
        if valor is None:
            return ''
        try:
            return str(Decimal(valor).normalize())
        except (InvalidOperation, TypeError, ValueError):
            return str(valor)

    return f'{normalizar(latitud)}, {normalizar(longitud)}'


def _agregar_cambio(cambios, label, anterior, nuevo):
    if str(anterior or '') != str(nuevo or ''):
        cambios.append((label, str(anterior or 'Sin valor'), str(nuevo or 'Sin valor')))


def _resumen_ticket(ticket):
    """Antecedentes del ticket para el equipo que lo recibe por primera vez."""
    lineas = [f'Empresa: {ticket.empresa.nombre} ({ticket.empresa.rut})']
    if ticket.contrato:
        lineas.append(f'Contrato: {ticket.contrato.codigo} - {ticket.contrato.nombre}')
    plazo = ticket.plazo_dias_habiles
    lineas.extend([
        f'Área: {ticket.area.nombre}',
        f'Estado actual: {ticket.get_estado_display()}',
        f'Prioridad: {ticket.prioridad.nombre}',
        f'Plazo: {plazo} día{"s" if plazo != 1 else ""} hábil{"es" if plazo != 1 else ""}',
        f'Fecha de vencimiento: {ticket.fecha_vencimiento.strftime("%d-%m-%Y")}',
    ])
    for etiqueta, valor in (
        ('Descripción', ticket.descripcion),
        ('Dirección', ticket.direccion),
        ('Sector', ticket.sector),
        ('Referencia de ubicación', ticket.referencia_ubicacion),
        ('Responsable municipal', ticket.responsable.nombre if ticket.responsable else ''),
    ):
        if valor:
            lineas.append(f'{etiqueta}: {valor}')
    return '\n'.join(lineas)


def _notificar_internos(
    ticket, texto, usuarios, excluir_id=None, contrato=None, vincular_ticket=True,
    titulo=None,
):
    ids = {
        usuario_id for usuario_id in usuarios
        if usuario_id and usuario_id != excluir_id
    }
    if not ids:
        return
    Notificacion.objects.bulk_create([
        Notificacion(
            usuario_id=usuario_id,
            ticket=ticket if vincular_ticket else None,
            contrato=None if vincular_ticket else contrato,
            tipo=TipoActuacion.EDICION,
            texto=texto,
        )
        for usuario_id in ids
    ])
    correos = list(
        Usuario.objects.filter(id__in=ids, is_active=True)
        .exclude(email='').values_list('email', flat=True)
    )
    titulo = titulo or ('Ticket editado' if vincular_ticket else 'Ticket reasignado')
    enviar_correo(
        correos,
        f"[{ticket.codigo}] {titulo} - Municipalidad de Nacimiento",
        (
            f"Estimado/a,\n\n"
            f"{texto}\n\n"
            f"Ingrese a la plataforma para revisar los antecedentes correspondientes."
        ),
        titulo=titulo,
    )


@transaction.atomic
def editar_ticket_servicio(
    ticket: Ticket,
    usuario: Usuario,
    empresa_rut: str,
    contrato_codigo: str,
    area_nombre: str,
    prioridad_nombre: str,
    fecha_observacion,
    descripcion: str,
    direccion: str,
    sector: str = '',
    referencia_ubicacion: str = '',
    latitud=None,
    longitud=None,
    responsable: Optional[Usuario] = None,
) -> Ticket:
    ticket = Ticket.objects.select_for_update(of=('self',)).select_related(
        'empresa', 'area', 'prioridad', 'contrato', 'creado_por', 'supervisor__usuario',
    ).get(pk=ticket.pk)
    if not puede_editar_ticket(usuario, ticket):
        raise PermissionDenied('El plazo para editar este ticket venció, el ticket no admite ediciones o no tienes permiso para hacerlo.')

    empresa_anterior = ticket.empresa
    empresa = Empresa.objects.filter(rut__iexact=str(empresa_rut or '').strip()).first()
    if not empresa:
        rut_limpio = str(empresa_rut or '').replace('.', '').replace('-', '').strip()
        if rut_limpio:
            empresa = Empresa.objects.filter(rut__icontains=rut_limpio).first()
    if not empresa or not empresa.activo:
        raise ValidationError({'empresa_rut': 'Selecciona una empresa activa válida.'})

    hoy = hoy_en_chile()
    contrato = Contrato.objects.filter(
        codigo__iexact=str(contrato_codigo or '').strip(),
        empresa=empresa,
        activo=True,
        fecha_inicio__lte=hoy,
        fecha_termino__gte=hoy,
    ).first()
    if not contrato:
        raise ValidationError({'contrato': 'La empresa seleccionada no cuenta con el contrato vigente indicado.'})

    if not empresa.supervisores_activos.exists():
        raise ValidationError({'empresa_rut': Empresa.MENSAJE_SIN_SUPERVISORES})

    area = Area.objects.filter(nombre__iexact=str(area_nombre or '').strip(), activo=True).first()
    if not area:
        raise ValidationError({'area': 'Selecciona un área municipal activa válida.'})
    validar_area_creacion(usuario, area)

    cambio_area = area.pk != ticket.area_id
    if cambio_area:
        if responsable is None:
            raise ValidationError({
                'responsable_id': 'Selecciona un inspector responsable para el área de destino.'
            })
        if responsable.rol != RolUsuario.USUARIO_MUNICIPAL:
            raise ValidationError({
                'responsable_id': 'El responsable debe ser un inspector municipal.'
            })
        validar_responsable_ticket(responsable, area)
    elif responsable is not None and responsable.pk != ticket.responsable_id:
        raise ValidationError({
            'responsable_id': 'Solo puedes cambiar al responsable cuando cambias el área del ticket.'
        })

    prioridad = Prioridad.objects.filter(
        nombre__iexact=str(prioridad_nombre or '').strip(),
        activo=True,
    ).first()
    if not prioridad:
        prioridad = Prioridad.objects.filter(
            nombre__iexact=str(prioridad_nombre or '').replace('_', ' ').strip(),
            activo=True,
        ).first()
    if not prioridad:
        raise ValidationError({'prioridad': 'Selecciona una prioridad activa válida.'})

    fecha = _parsear_fecha_observacion(fecha_observacion)
    if fecha != ticket.fecha_observacion and not puede_modificar_fecha_observacion(usuario):
        raise ValidationError({'fecha_observacion': 'No tienes permiso para modificar la fecha de observación.'})

    descripcion = str(descripcion or '').strip()
    if not descripcion:
        raise ValidationError({'descripcion': 'Describe la observación detectada.'})
    plazo = prioridad.dias_habiles
    cambio_plazo = (
        fecha != ticket.fecha_observacion
        or prioridad.pk != ticket.prioridad_id
    )
    if cambio_plazo:
        vencimiento = calcular_fecha_vencimiento(fecha, plazo)
        if (
            ticket.fecha_vencimiento_original
            and ticket.fecha_vencimiento > ticket.fecha_vencimiento_original
        ):
            extension = _dias_habiles_entre(
                ticket.fecha_vencimiento_original,
                ticket.fecha_vencimiento,
            )
            vencimiento = calcular_fecha_vencimiento(vencimiento, extension)
    else:
        vencimiento = ticket.fecha_vencimiento
    direccion = str(direccion or '').strip()
    sector = str(sector or '').strip()
    referencia_ubicacion = str(referencia_ubicacion or '').strip()

    cambios = []
    if cambio_area:
        _agregar_cambio(
            cambios, 'Responsable municipal',
            ticket.responsable.nombre if ticket.responsable else '',
            responsable.nombre,
        )
    _agregar_cambio(
        cambios, 'Empresa',
        f'{empresa_anterior.nombre} ({empresa_anterior.rut})',
        f'{empresa.nombre} ({empresa.rut})',
    )
    _agregar_cambio(cambios, 'Contrato', ticket.contrato.codigo if ticket.contrato else '', contrato.codigo)
    _agregar_cambio(cambios, 'Área responsable', ticket.area.nombre, area.nombre)
    _agregar_cambio(cambios, 'Prioridad', ticket.prioridad.nombre, prioridad.nombre)
    _agregar_cambio(cambios, 'Fecha de observación', ticket.fecha_observacion, fecha)
    _agregar_cambio(cambios, 'Descripción', ticket.descripcion, descripcion)
    _agregar_cambio(cambios, 'Dirección', ticket.direccion, direccion)
    _agregar_cambio(cambios, 'Sector', ticket.sector, sector)
    _agregar_cambio(cambios, 'Referencia de ubicación', ticket.referencia_ubicacion, referencia_ubicacion)
    _agregar_cambio(
        cambios, 'Coordenadas',
        _texto_coordenadas(ticket.latitud, ticket.longitud),
        _texto_coordenadas(latitud, longitud),
    )
    _agregar_cambio(cambios, 'Plazo (días hábiles)', ticket.plazo_dias_habiles, plazo)
    _agregar_cambio(cambios, 'Fecha de vencimiento', ticket.fecha_vencimiento, vencimiento)
    if not cambios:
        return ticket

    cambio_empresa = empresa.pk != empresa_anterior.pk
    if cambio_empresa:
        contrato_anterior = (
            ticket.contrato
            if ticket.contrato and ticket.contrato.empresa_id == empresa_anterior.pk
            else Contrato.objects.filter(empresa=empresa_anterior).first()
        )
        if contrato_anterior:
            # Se enlaza al contrato anterior: el equipo saliente ya no puede abrir el ticket.
            _notificar_internos(
                ticket,
                f'El ticket {ticket.codigo} fue reasignado a {empresa.nombre} y ya no está asociado a tu empresa.',
                list(empresa_anterior.supervisores_activos.values_list('usuario_id', flat=True)),
                excluir_id=usuario.pk,
                contrato=contrato_anterior,
                vincular_ticket=False,
            )

    ticket.empresa = empresa
    ticket.contrato = contrato
    ticket.area = area
    if cambio_area:
        ticket.responsable = responsable
        if responsable != usuario:
            TicketParticipante.objects.get_or_create(
                ticket=ticket,
                usuario=responsable,
                defaults={'rol': RolParticipante.MUNICIPAL},
            )
    ticket.prioridad = prioridad
    ticket.fecha_observacion = fecha
    ticket.descripcion = descripcion
    ticket.direccion = str(direccion or '').strip()
    ticket.sector = str(sector or '').strip()
    ticket.referencia_ubicacion = str(referencia_ubicacion or '').strip()
    ticket.latitud = latitud
    ticket.longitud = longitud
    ticket.plazo_dias_habiles = plazo
    ticket.fecha_vencimiento = vencimiento
    if cambio_empresa:
        ticket.supervisor = None
    ticket.save()

    detalle = '\n'.join(f'- {label}: {anterior} → {nuevo}' for label, anterior, nuevo in cambios)
    ultimo_ciclo = (
        TicketActuacion.objects.filter(ticket=ticket)
        .order_by('-ciclo')
        .values_list('ciclo', flat=True)
        .first()
    ) or 1
    TicketActuacion.objects.create(
        ticket=ticket,
        usuario=usuario,
        tipo=TipoActuacion.EDICION,
        ciclo=ultimo_ciclo,
        contenido=f'Se editó el ticket:\n{detalle}',
        estado_anterior=ticket.estado,
        estado_nuevo=ticket.estado,
    )

    destinatarios = set(
        ticket.empresa.supervisores_activos.values_list('usuario_id', flat=True)
    )
    if ticket.supervisor and ticket.supervisor.usuario_id:
        destinatarios.add(ticket.supervisor.usuario_id)
    if ticket.responsable_id:
        destinatarios.add(ticket.responsable_id)
    if cambio_empresa:
        texto = (
            f'El ticket {ticket.codigo} fue reasignado a {ticket.empresa.nombre} '
            f'por {usuario.nombre}.\n\n'
            f'{_resumen_ticket(ticket)}\n\n'
            f'Cambios registrados:\n{detalle}'
        )
    else:
        texto = f'El ticket {ticket.codigo} fue editado por {usuario.nombre}:\n{detalle}'
    _notificar_internos(
        ticket,
        texto,
        destinatarios,
        excluir_id=usuario.pk,
        titulo='Ticket reasignado a su empresa' if cambio_empresa else None,
    )
    return ticket


@transaction.atomic
def registrar_actuacion_servicio(
    ticket: Ticket,
    usuario: Usuario,
    tipo: str,
    texto: str = "",
    archivos: Optional[List] = None,
    dias_postergacion: Optional[int] = None,
) -> TicketActuacion:
    """
    Registra una actuación en la bitácora del ticket (comentario, respuesta, conformidad, cierre, etc.)
    y efectúa la transición de estado correspondiente.
    """
    if len(texto or '') > MAX_TEXTO_LARGO:
        raise ValidationError({
            'detail': f'El texto no puede superar los {MAX_TEXTO_LARGO} caracteres.'
        })
    validar_archivos_adjuntos(archivos)
    # La validación y la escritura usan el estado vigente bajo el mismo bloqueo.
    ticket = Ticket.objects.select_for_update().get(pk=ticket.pk)
    validar_participacion(usuario, ticket)
    # Normalizar tipos provenientes del frontend
    tipo_normalizado = tipo.strip().lower()
    mapping_tipos = {
        'creacion': TipoActuacion.CREACION,
        'comentario': TipoActuacion.COMENTARIO,
        'observacion': TipoActuacion.OBSERVACION,
        'respuesta': TipoActuacion.RESPUESTA_EMPRESA,
        'respuesta_empresa': TipoActuacion.RESPUESTA_EMPRESA,
        'response': TipoActuacion.RESPUESTA_EMPRESA,
        'solicitud_subsanacion': TipoActuacion.SOLICITUD_SUBSANACION,
        'request_subsanation': TipoActuacion.SOLICITUD_SUBSANACION,
        'notificacion': TipoActuacion.NOTIFICACION,
        'recordatorio': TipoActuacion.RECORDATORIO,
        'cambio_estado': TipoActuacion.CAMBIO_ESTADO,
        'vencimiento': TipoActuacion.VENCIMIENTO,
        'conformidad': TipoActuacion.CONFORMIDAD,
        'cierre': TipoActuacion.CIERRE,
        'reapertura': TipoActuacion.REAPERTURA,
    }

    tipo_db = mapping_tipos.get(tipo_normalizado)
    if not tipo_db:
        # Fallback si ya vino en uppercase exacto
        tipo_db = tipo.lower()

    if usuario.rol == RolUsuario.SUPERVISOR_EMPRESA and tipo_db not in (
        TipoActuacion.RESPUESTA_EMPRESA, TipoActuacion.COMENTARIO,
    ):
        raise PermissionDenied('Los supervisores solo pueden comentar o responder tickets de su empresa.')
    if tipo_db not in (
        TipoActuacion.COMENTARIO, TipoActuacion.OBSERVACION, TipoActuacion.RESPUESTA_EMPRESA,
        TipoActuacion.SOLICITUD_SUBSANACION, TipoActuacion.CONFORMIDAD,
        TipoActuacion.CIERRE, TipoActuacion.REAPERTURA,
    ):
        raise ValidationError('El tipo de actuación no es válido para registro manual.')
    if ticket.es_borrador and tipo_db not in (TipoActuacion.COMENTARIO, TipoActuacion.OBSERVACION):
        raise ValidationError('El borrador debe publicarse antes de cambiar su estado.')

    dias_postergacion = (
        _normalizar_dias_postergacion(dias_postergacion)
        if tipo_db == TipoActuacion.SOLICITUD_SUBSANACION
        else None
    )

    estado_anterior = ticket.estado
    estado_nuevo = estado_anterior

    # Determinar ciclo actual
    ultimo_ciclo = (
        TicketActuacion.objects.filter(ticket=ticket)
        .order_by('-ciclo')
        .values_list('ciclo', flat=True)
        .first()
    ) or 1

    # Definir transición de estado según el tipo de actuación
    if tipo_db == TipoActuacion.RESPUESTA_EMPRESA:
        estado_nuevo = EstadoTicket.RESPONDIDO
    elif tipo_db == TipoActuacion.SOLICITUD_SUBSANACION:
        estado_nuevo = EstadoTicket.REQUIERE_NUEVA_SUBSANACION
        ultimo_ciclo += 1
    elif tipo_db == TipoActuacion.CONFORMIDAD:
        estado_nuevo = EstadoTicket.SUBSANADO_CONFORME
    elif tipo_db == TipoActuacion.CIERRE:
        estado_nuevo = EstadoTicket.CERRADO
    elif tipo_db == TipoActuacion.REAPERTURA:
        estado_nuevo = EstadoTicket.REQUIERE_NUEVA_SUBSANACION
        ultimo_ciclo += 1

    # Se valida también si la solicitud intenta repetir el estado actual.
    validar_transicion_estado(ticket, estado_nuevo, usuario, tipo_db)

    cambio_vencimiento = False
    if tipo_db == TipoActuacion.SOLICITUD_SUBSANACION:
        hoy = hoy_en_chile()
        if dias_postergacion is None and ticket.fecha_vencimiento < hoy:
            raise ValidationError({
                'dias_postergacion': (
                    'El ticket está vencido: debes indicar un nuevo plazo en días hábiles.'
                )
            })
        if dias_postergacion is not None:
            nueva_fecha = calcular_fecha_vencimiento(hoy, dias_postergacion)
            if nueva_fecha <= ticket.fecha_vencimiento:
                raise ValidationError({
                    'dias_postergacion': (
                        'El nuevo plazo debe ser posterior al vencimiento actual '
                        f'({ticket.fecha_vencimiento.strftime("%d-%m-%Y")}).'
                    )
                })
            fecha_anterior = ticket.fecha_vencimiento
            ticket.fecha_vencimiento_original = (
                ticket.fecha_vencimiento_original or fecha_anterior
            )
            ticket.fecha_vencimiento = nueva_fecha
            cambio_vencimiento = True
            unidad = 'día hábil' if dias_postergacion == 1 else 'días hábiles'
            detalle_plazo = (
                f'Plazo extendido: {dias_postergacion} {unidad} desde la fecha de la solicitud. '
                f'Vencimiento anterior: {fecha_anterior.strftime("%d-%m-%Y")}. '
                f'Nuevo vencimiento: {nueva_fecha.strftime("%d-%m-%Y")}.'
            )
            texto = f'{texto}\n\n{detalle_plazo}' if texto.strip() else detalle_plazo

    if tipo_db == TipoActuacion.CONFORMIDAD:
        ticket.fecha_subsanado = timezone.now()
        ticket.subsanado_por = usuario
    elif tipo_db == TipoActuacion.CIERRE:
        ticket.fecha_cierre = timezone.now()
        ticket.cerrado_por = usuario
        ticket.comentario_cierre = texto
    elif tipo_db in (TipoActuacion.REAPERTURA, TipoActuacion.SOLICITUD_SUBSANACION):
        ticket.fecha_subsanado = None
        ticket.subsanado_por = None
        ticket.fecha_cierre = None
        ticket.cerrado_por = None
        ticket.comentario_cierre = None

    if estado_nuevo != estado_anterior or cambio_vencimiento:
        ticket.estado = estado_nuevo
        ticket.save()

    actuacion = TicketActuacion.objects.create(
        ticket=ticket,
        usuario=usuario,
        tipo=tipo_db,
        ciclo=ultimo_ciclo,
        contenido=texto,
        estado_anterior=estado_anterior,
        estado_nuevo=estado_nuevo,
    )

    # Agregar al usuario como participante si no estaba
    if not TicketParticipante.objects.filter(ticket=ticket, usuario=usuario).exists():
        rol = (
            RolParticipante.SUPERVISOR
            if usuario.rol == RolUsuario.SUPERVISOR_EMPRESA
            else RolParticipante.MUNICIPAL
        )
        TicketParticipante.objects.create(ticket=ticket, usuario=usuario, rol=rol)

    # Procesar archivos adjuntos de la actuación
    if archivos:
        for idx, archivo in enumerate(archivos):
            TicketAdjunto.objects.create(
                ticket=ticket,
                actuacion=actuacion,
                subido_por=usuario,
                tipo=tipo_adjunto_por_archivo(archivo),
                nombre_archivo=getattr(archivo, 'name', f"adjunto_{idx+1}.jpg"),
                archivo=archivo,
                mime_type=getattr(archivo, 'content_type', 'image/jpeg'),
                tamano_bytes=getattr(archivo, 'size', None),
                orden=idx,
            )

    if not ticket.es_borrador:
        notificar_evento_servicio(
            ticket=ticket,
            tipo=tipo_db,
            texto=texto or f"Actualización de estado a {ticket.get_estado_display()}",
            actor=usuario,
        )

    return actuacion


def generar_enlace_consulta_servicio(ticket: Ticket, usuario: Usuario) -> TicketEnlaceConsulta:
    """
    Genera un token seguro y no predecible para consulta externa del ticket.
    """
    validar_generacion_enlace(usuario, ticket)
    token = secrets.token_urlsafe(32)
    enlace = TicketEnlaceConsulta.objects.create(
        ticket=ticket,
        token=token,
        creado_por=usuario,
        activo=True,
    )
    return enlace


def notificar_evento_servicio(
    ticket: Ticket,
    tipo: str,
    texto: str,
    actor: Optional[Usuario] = None,
) -> None:
    """
    Genera notificaciones in-app y despacha correos a los involucrados del ticket.
    """
    if ticket.es_borrador:
        return
    destinatarios_ids = set(
        ticket.participantes.select_related('usuario').values_list('usuario_id', flat=True)
    )
    if ticket.creado_por_id:
        destinatarios_ids.add(ticket.creado_por_id)
    if ticket.responsable_id:
        destinatarios_ids.add(ticket.responsable_id)
    destinatarios_ids.update(ticket.empresa.supervisores_activos.values_list('usuario_id', flat=True))

    if actor:
        destinatarios_ids.discard(actor.id)

    destinatarios = [
        usuario for usuario in Usuario.objects.filter(
            id__in=destinatarios_ids, is_active=True,
        ).select_related('area', 'perfil_supervisor__empresa')
        if puede_recibir_notificacion(usuario, ticket)
    ]
    # In-app notifications
    notificaciones_objs = [
        Notificacion(
            usuario=u,
            ticket=ticket,
            tipo=tipo,
            texto=texto,
        )
        for u in destinatarios
    ]
    Notificacion.objects.bulk_create(notificaciones_objs)

    # Email notification
    normalizar = lambda correo: correo.strip().lower()
    emails = {normalizar(u.email): u.email.strip() for u in destinatarios if u.email}
    adicionales = list(
        DestinatarioNotificacion.objects.filter(activo=True).filter(
            Q(area_id=ticket.area_id) | Q(empresa_id=ticket.empresa_id)
        ).values_list('correo', flat=True)
    )
    cuentas = {}
    for usuario in Usuario.objects.annotate(correo_normalizado=Lower('email')).filter(
        correo_normalizado__in=[normalizar(correo) for correo in adicionales],
    ).select_related('area', 'perfil_supervisor__empresa'):
        correo = normalizar(usuario.email)
        cuentas[correo] = cuentas.get(correo, False) or (
            usuario.is_active and puede_recibir_notificacion(usuario, ticket)
        )
    for correo in adicionales:
        clave = normalizar(correo)
        if cuentas.get(clave, True):
            emails.setdefault(clave, correo.strip())
    if actor and actor.email:
        emails.pop(normalizar(actor.email), None)
    if emails:
        titulo = TITULOS_EVENTO.get(tipo, 'Actualización de ticket')
        asunto = f"[{ticket.codigo}] {titulo} - Municipalidad de Nacimiento"
        cuerpo = (
            f"Estimado/a,\n\n"
            f"Se ha registrado la siguiente actuación en el ticket {ticket.codigo}:\n\n"
            f"Empresa: {ticket.empresa.nombre}\n"
            f"Área: {ticket.area.nombre}\n"
            f"Estado actual: {ticket.get_estado_display()}\n\n"
            f"Detalle:\n{texto}\n\n"
            f"Ingrese a la plataforma para revisar los antecedentes correspondientes."
        )
        enviar_correo(list(emails.values()), asunto, cuerpo, titulo=titulo)

