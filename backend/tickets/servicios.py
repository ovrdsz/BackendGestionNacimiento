import secrets
from datetime import date, timedelta
from typing import Optional, List
from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models.functions import Lower
from django.utils import timezone
from rest_framework.exceptions import ValidationError, PermissionDenied

from configuracion.models import Feriado, Prioridad, Area, DestinatarioNotificacion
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
    puede_recibir_notificacion,
    puede_gestionar_ticket, puede_reabrir_ticket,
)


def hoy_en_chile() -> date:
    """Retorna la fecha actual en la zona horaria del sistema (America/Santiago)."""
    return timezone.localdate()


def tipo_adjunto_por_archivo(archivo) -> str:
    """Distingue fotografías de antecedentes según el tipo MIME recibido."""
    mime = getattr(archivo, 'content_type', '') or ''
    return TipoAdjunto.FOTOGRAFIA if mime.startswith('image/') else TipoAdjunto.DOCUMENTO


def calcular_fecha_vencimiento(fecha_inicio: date, dias_habiles: int) -> date:
    """
    Calcula la fecha de vencimiento sumando días hábiles a la fecha_inicio.
    Excluye sábados, domingos y feriados registrados en el modelo Feriado.
    """
    if dias_habiles <= 0:
        return fecha_inicio

    feriados_set = set(
        Feriado.objects.filter(
            fecha__gte=fecha_inicio,
            fecha__lte=fecha_inicio + timedelta(days=dias_habiles * 3 + 30)
        ).values_list('fecha', flat=True)
    )

    fecha_cursor = fecha_inicio
    dias_restantes = dias_habiles

    while dias_restantes > 0:
        fecha_cursor += timedelta(days=1)
        # 5 = Sábado, 6 = Domingo
        if fecha_cursor.weekday() < 5 and fecha_cursor not in feriados_set:
            dias_restantes -= 1

    return fecha_cursor


def contar_dias_habiles(desde: date, hasta: date) -> int:
    """
    Cuenta días hábiles estrictos entre dos fechas (exclusivo inicio, inclusivo fin).
    """
    if desde >= hasta:
        return 0

    feriados_set = set(
        Feriado.objects.filter(fecha__gt=desde, fecha__lte=hasta).values_list('fecha', flat=True)
    )

    dias = 0
    cursor = desde
    while cursor < hasta:
        cursor += timedelta(days=1)
        if cursor.weekday() < 5 and cursor not in feriados_set:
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

    # 2. Conformidad
    if tipo_actuacion == TipoActuacion.CONFORMIDAD:
        if not puede_gestionar_ticket(usuario, ticket):
            raise PermissionDenied("El usuario no tiene la facultad requerida para otorgar conformidad técnica.")
        if estado_actual not in [EstadoTicket.RESPONDIDO, EstadoTicket.ABIERTO, EstadoTicket.REQUIERE_NUEVA_SUBSANACION]:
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
        if estado_actual not in [EstadoTicket.RESPONDIDO, EstadoTicket.VENCIDO]:
            raise ValidationError(f"No se puede solicitar nueva subsanación si el ticket está en estado {estado_actual}.")


@transaction.atomic
def crear_ticket_servicio(
    creador: Usuario,
    empresa: Empresa,
    area: Area,
    prioridad: Prioridad,
    descripcion: str,
    fecha_observacion: date,
    supervisor: Optional[Supervisor] = None,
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
    validar_area_creacion(creador, area)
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


@transaction.atomic
def registrar_actuacion_servicio(
    ticket: Ticket,
    usuario: Usuario,
    tipo: str,
    texto: str = "",
    archivos: Optional[List] = None,
) -> TicketActuacion:
    """
    Registra una actuación en la bitácora del ticket (comentario, respuesta, conformidad, cierre, etc.)
    y efectúa la transición de estado correspondiente.
    """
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

    if estado_nuevo != estado_anterior:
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
    adicionales = list(DestinatarioNotificacion.objects.filter(activo=True).values_list('correo', flat=True))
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
        asunto = f"[{ticket.codigo}] Actualización: {ticket.get_estado_display()} - Municipalidad de Nacimiento"
        cuerpo = (
            f"Estimado/a,\n\n"
            f"Se ha registrado una actualización en el ticket {ticket.codigo}:\n\n"
            f"Tipo de evento: {tipo}\n"
            f"Empresa: {ticket.empresa.nombre}\n"
            f"Área: {ticket.area.nombre}\n"
            f"Estado actual: {ticket.get_estado_display()}\n\n"
            f"Detalle:\n{texto}\n\n"
            f"Ingrese a la plataforma para revisar los antecedentes correspondientes.\n\n"
            f"Ilustre Municipalidad de Nacimiento - Plataforma de Fiscalización de Contratos."
        )
        try:
            from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', 'no-reply@nacimiento.cl')
            send_mail(
                subject=asunto,
                message=cuerpo,
                from_email=from_email,
                recipient_list=list(emails.values()),
                fail_silently=True,
            )
        except Exception:
            pass

