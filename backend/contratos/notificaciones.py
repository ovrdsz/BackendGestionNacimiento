from django.db.models import Q

from backend.correo import enviar_correo
from tickets.models import Notificacion, Ticket, TicketParticipante, TipoActuacion
from usuarios.models import RolUsuario, Usuario

TITULOS_CONTRATO = {
    TipoActuacion.ACTUALIZACION_CONTRATO: 'Contrato actualizado',
    TipoActuacion.POR_VENCER_CONTRATO: 'Contrato por vencer',
    TipoActuacion.VENCIMIENTO_CONTRATO: 'Contrato vencido',
}


def destinatarios_contrato(contrato):
    """Usuarios internos y de la empresa que deben conocer los avisos del contrato."""
    directivos = set(
        Usuario.objects.filter(
            is_active=True,
            rol__in=[RolUsuario.ADMINISTRADOR, RolUsuario.DIRECTOR],
        ).values_list('id', flat=True)
    )
    supervisores = set(
        contrato.empresa.supervisores_activos.values_list('usuario_id', flat=True)
    )
    tickets = Ticket.objects.filter(contrato=contrato, es_borrador=False)
    municipales = set(tickets.values_list('creado_por_id', flat=True))
    municipales.update(
        TicketParticipante.objects.filter(ticket__in=tickets).values_list('usuario_id', flat=True)
    )

    return Usuario.objects.filter(
        Q(id__in=directivos)
        | Q(id__in=supervisores)
        | Q(id__in=municipales, rol=RolUsuario.USUARIO_MUNICIPAL),
        is_active=True,
    ).distinct()


def notificar_contrato(contrato, tipo, texto, clave_evento):
    nuevos = [
        usuario for usuario in destinatarios_contrato(contrato)
        if Notificacion.objects.get_or_create(
            usuario=usuario,
            contrato=contrato,
            clave_evento=clave_evento,
            defaults={'tipo': tipo, 'texto': texto},
        )[1]
    ]
    if nuevos:
        titulo = TITULOS_CONTRATO.get(tipo, 'Aviso de contrato')
        enviar_correo(
            [usuario.email for usuario in nuevos],
            f"[{contrato.codigo}] {titulo} - Municipalidad de Nacimiento",
            (
                f"Estimado/a,\n\n"
                f"Se ha registrado un aviso en el contrato {contrato.codigo} ({contrato.nombre}):\n\n"
                f"{texto}\n\n"
                f"Ingrese a la plataforma para revisar los antecedentes correspondientes."
            ),
            titulo=titulo,
        )


def notificar_actualizacion_contrato(contrato, fecha_anterior):
    notificar_contrato(
        contrato=contrato,
        tipo=TipoActuacion.ACTUALIZACION_CONTRATO,
        texto=(
            f"El contrato {contrato.codigo} ({contrato.nombre}) extendió su fecha de término "
            f"del {fecha_anterior.strftime('%d-%m-%Y')} al {contrato.fecha_termino.strftime('%d-%m-%Y')}."
        ),
        clave_evento=f"actualizacion:{fecha_anterior.isoformat()}:{contrato.fecha_termino.isoformat()}",
    )
