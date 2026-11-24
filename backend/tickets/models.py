import uuid
from django.conf import settings
from django.db import models
from django.core.exceptions import ValidationError
from django.utils import timezone


class EstadoTicket(models.TextChoices):
    ABIERTO = 'ABIERTO', 'Abierto'
    RESPONDIDO = 'RESPONDIDO', 'Respondido'
    REQUIERE_NUEVA_SUBSANACION = 'REQUIERE_NUEVA_SUBSANACION', 'Requiere Nueva Subsanación'
    VENCIDO = 'VENCIDO', 'Vencido'
    SUBSANADO_CONFORME = 'SUBSANADO_CONFORME', 'Subsanado Conforme'
    CERRADO = 'CERRADO', 'Cerrado'


class OrigenUbicacion(models.TextChoices):
    AUTOMATICA = 'automatica', 'Automática (GPS)'
    MANUAL = 'manual', 'Manual'


class RolParticipante(models.TextChoices):
    CREADOR = 'creador', 'Creador'
    MUNICIPAL = 'municipal', 'Participante Municipal'
    SUPERVISOR = 'supervisor', 'Supervisor de Empresa'


class TipoActuacion(models.TextChoices):
    CREACION = 'creacion', 'Creación de Ticket'
    COMENTARIO = 'comentario', 'Comentario'
    OBSERVACION = 'observacion', 'Observación Adicional'
    RESPUESTA_EMPRESA = 'respuesta_empresa', 'Respuesta de Empresa'
    SOLICITUD_SUBSANACION = 'solicitud_subsanacion', 'Solicitud de Nueva Subsanación'
    NOTIFICACION = 'notificacion', 'Notificación'
    RECORDATORIO = 'recordatorio', 'Recordatorio de Vencimiento'
    CAMBIO_ESTADO = 'cambio_estado', 'Cambio de Estado'
    VENCIMIENTO = 'vencimiento', 'Plazo Vencido'
    CONFORMIDAD = 'conformidad', 'Declaración de Conformidad'
    CIERRE = 'cierre', 'Cierre del Ticket'
    REAPERTURA = 'reapertura', 'Reapertura de Ticket'
    EDICION = 'edicion', 'Edición de Ticket'
    ACTUALIZACION_CONTRATO = 'actualizacion_contrato', 'Actualización de Contrato'
    POR_VENCER_CONTRATO = 'por_vencer_contrato', 'Contrato por Vencer'
    VENCIMIENTO_CONTRATO = 'vencimiento_contrato', 'Contrato Vencido'


class TipoAdjunto(models.TextChoices):
    FOTOGRAFIA = 'fotografia', 'Fotografía'
    DOCUMENTO = 'documento', 'Documento'


class Ticket(models.Model):
    codigo = models.CharField(
        max_length=30,
        unique=True,
        db_index=True,
        verbose_name="Código visible",
        help_text="Formato correlativo anual, ej: FIS-2026-0001",
    )
    numero = models.PositiveIntegerField(
        verbose_name="Número correlativo",
        help_text="Correlativo entero dentro del año",
    )
    anio = models.PositiveIntegerField(
        default=2026,
        verbose_name="Año del ticket",
    )

    empresa = models.ForeignKey(
        'contratos.Empresa',
        on_delete=models.PROTECT,
        related_name='tickets',
        verbose_name='Empresa fiscalizada',
    )
    area = models.ForeignKey(
        'configuracion.Area',
        on_delete=models.PROTECT,
        related_name='tickets',
        verbose_name='Área municipal responsable',
    )
    supervisor = models.ForeignKey(
        'contratos.Supervisor',
        on_delete=models.PROTECT,
        related_name='tickets',
        null=True,
        blank=True,
        verbose_name='Supervisor asignado',
    )
    contrato = models.ForeignKey(
        'contratos.Contrato',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='tickets',
        verbose_name='Contrato asociado',
    )
    prioridad = models.ForeignKey(
        'configuracion.Prioridad',
        on_delete=models.PROTECT,
        related_name='tickets',
        verbose_name='Prioridad',
    )
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='tickets_creados',
        verbose_name='Usuario creador',
    )
    responsable = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='tickets_responsables',
        null=True,
        blank=True,
        verbose_name='Responsable municipal',
        help_text='Inspector, director o administrador a cargo de la revisión del ticket',
    )

    estado = models.CharField(
        max_length=40,
        choices=EstadoTicket.choices,
        default=EstadoTicket.ABIERTO,
        db_index=True,
        verbose_name='Estado del ticket',
    )
    es_borrador = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name='Es borrador',
        help_text='Si es borrador, no se notifica ni se expone a la empresa',
    )
    descripcion = models.TextField(verbose_name='Descripción de la observación')

    # Plazos y cómputo
    fecha_observacion = models.DateField(
        default=timezone.now,
        verbose_name='Fecha de la observación en terreno',
    )
    fecha_creacion = models.DateTimeField(
        auto_now_add=True,
        db_index=True,
        verbose_name='Fecha y hora de creación',
    )
    plazo_dias_habiles = models.PositiveIntegerField(
        verbose_name='Plazo en días hábiles',
        help_text='Copia inmutable del plazo al momento de emitir',
    )
    fecha_vencimiento = models.DateField(
        db_index=True,
        verbose_name='Fecha de vencimiento',
    )
    fecha_vencimiento_original = models.DateField(
        null=True,
        blank=True,
        verbose_name='Fecha de vencimiento original',
        help_text='Se conserva al postergar el plazo del ticket',
    )

    # Ubicación y Georreferenciación
    origen_ubicacion = models.CharField(
        max_length=20,
        choices=OrigenUbicacion.choices,
        default=OrigenUbicacion.MANUAL,
        verbose_name='Origen de ubicación',
    )
    direccion = models.CharField(max_length=250, blank=True, null=True, verbose_name='Dirección')
    sector = models.CharField(max_length=150, blank=True, null=True, verbose_name='Sector / Lugar')
    referencia_ubicacion = models.CharField(
        max_length=250,
        blank=True,
        null=True,
        verbose_name='Referencia de ubicación',
    )
    latitud = models.DecimalField(
        max_digits=10,
        decimal_places=7,
        null=True,
        blank=True,
        verbose_name='Latitud',
    )
    longitud = models.DecimalField(
        max_digits=10,
        decimal_places=7,
        null=True,
        blank=True,
        verbose_name='Longitud',
    )

    # Conformidad y Cierre (Acción expresa municipal)
    fecha_subsanado = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='Fecha de conformidad',
    )
    subsanado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='tickets_subsanados',
        verbose_name='Usuario que visó conformidad',
    )
    fecha_cierre = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='Fecha de cierre',
    )
    cerrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='tickets_cerrados',
        verbose_name='Usuario que cerró el ticket',
    )
    comentario_cierre = models.TextField(
        blank=True,
        null=True,
        verbose_name='Comentario final de cierre',
    )

    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Registrado el')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Modificado el')

    class Meta:
        db_table = 'tickets'
        verbose_name = 'Ticket de Fiscalización'
        verbose_name_plural = 'Tickets de Fiscalización'
        ordering = ['-fecha_creacion']
        indexes = [
            models.Index(fields=['estado', 'fecha_vencimiento']),
            models.Index(fields=['empresa', 'estado']),
            models.Index(fields=['area', 'estado']),
        ]

    def __str__(self):
        return f"{self.codigo} - {self.empresa.nombre} ({self.get_estado_display()})"

    def clean(self):
        super().clean()
        if self.es_borrador or not self.empresa_id:
            return
        anterior = type(self).objects.filter(pk=self.pk).values('es_borrador').first() if self.pk else None
        if (anterior is None or anterior['es_borrador']) and not self.empresa.supervisores_activos.exists():
            raise ValidationError({'empresa': self.empresa.MENSAJE_SIN_SUPERVISORES})

    @property
    def coordenadas_texto(self) -> str:
        if self.latitud is not None and self.longitud is not None:
            return f"{self.latitud}, {self.longitud}"
        return ""


class TicketParticipante(models.Model):
    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.CASCADE,
        related_name='participantes',
        verbose_name='Ticket',
    )
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='participaciones_tickets',
        verbose_name='Usuario participante',
    )
    rol = models.CharField(
        max_length=20,
        choices=RolParticipante.choices,
        default=RolParticipante.MUNICIPAL,
        verbose_name='Rol en el ticket',
    )
    agregado_en = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de incorporación')

    class Meta:
        db_table = 'ticket_participantes'
        verbose_name = 'Participante del Ticket'
        verbose_name_plural = 'Participantes del Ticket'
        unique_together = [('ticket', 'usuario')]

    def __str__(self):
        return f"{self.usuario.nombre} en {self.ticket.codigo}"


class TicketActuacion(models.Model):
    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.CASCADE,
        related_name='actuaciones',
        verbose_name='Ticket',
    )
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='actuaciones',
        verbose_name='Autor de la actuación',
        help_text='Nulo si la actuación fue automática por el sistema',
    )
    tipo = models.CharField(
        max_length=40,
        choices=TipoActuacion.choices,
        verbose_name='Tipo de actuación',
    )
    ciclo = models.PositiveIntegerField(
        default=1,
        verbose_name='Ciclo de subsanación',
        help_text='Contador incremental de ciclos observación-respuesta',
    )
    contenido = models.TextField(
        blank=True,
        null=True,
        verbose_name='Contenido / Comentario / Detalle de acciones',
    )
    estado_anterior = models.CharField(
        max_length=40,
        blank=True,
        null=True,
        verbose_name='Estado previo',
    )
    estado_nuevo = models.CharField(
        max_length=40,
        blank=True,
        null=True,
        verbose_name='Estado resultante',
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        db_index=True,
        verbose_name='Fecha y hora',
    )

    class Meta:
        db_table = 'ticket_actuaciones'
        verbose_name = 'Actuación de Bitácora'
        verbose_name_plural = 'Actuaciones de Bitácora'
        ordering = ['created_at']
        indexes = [
            models.Index(fields=['ticket', 'created_at']),
        ]

    def __str__(self):
        return f"[{self.ticket.codigo}] {self.get_tipo_display()} - {self.created_at.strftime('%Y-%m-%d %H:%M')}"


class TicketAdjunto(models.Model):
    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.CASCADE,
        related_name='adjuntos',
        verbose_name='Ticket',
    )
    actuacion = models.ForeignKey(
        TicketActuacion,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='adjuntos',
        verbose_name='Actuación vinculada',
        help_text='Nulo si corresponde a fotografías iniciales de creación',
    )
    subido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='adjuntos_subidos',
        verbose_name='Subido por',
    )
    tipo = models.CharField(
        max_length=20,
        choices=TipoAdjunto.choices,
        default=TipoAdjunto.FOTOGRAFIA,
        verbose_name='Tipo de adjunto',
    )
    nombre_archivo = models.CharField(max_length=255, verbose_name='Nombre original del archivo')
    archivo = models.FileField(
        upload_to='adjuntos_tickets/%Y/%m/',
        verbose_name='Archivo almacenado',
    )
    mime_type = models.CharField(max_length=100, blank=True, null=True, verbose_name='Tipo MIME')
    tamano_bytes = models.BigIntegerField(null=True, blank=True, verbose_name='Tamaño en bytes')
    orden = models.PositiveIntegerField(default=0, verbose_name='Orden')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de subida')

    class Meta:
        db_table = 'ticket_adjuntos'
        verbose_name = 'Adjunto de Ticket'
        verbose_name_plural = 'Adjuntos de Ticket'
        ordering = ['orden', 'created_at']

    def __str__(self):
        return f"{self.nombre_archivo} ({self.ticket.codigo})"


class TicketEnlaceConsulta(models.Model):
    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.CASCADE,
        related_name='enlaces_consulta',
        verbose_name='Ticket vinculado',
    )
    token = models.CharField(
        max_length=64,
        unique=True,
        db_index=True,
        verbose_name='Token público de acceso',
    )
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='enlaces_generados',
        verbose_name='Usuario emisor',
    )
    activo = models.BooleanField(default=True, verbose_name='Activo')
    expira_en = models.DateTimeField(null=True, blank=True, verbose_name='Fecha de expiración')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de emisión')

    class Meta:
        db_table = 'ticket_enlaces_consulta'
        verbose_name = 'Enlace de Consulta Pública'
        verbose_name_plural = 'Enlaces de Consulta Pública'
        ordering = ['-created_at']

    def __str__(self):
        return f"Token consulta para {self.ticket.codigo}"


class Notificacion(models.Model):
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notificaciones',
        verbose_name='Destinatario',
    )
    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='notificaciones',
        verbose_name='Ticket vinculado',
    )
    contrato = models.ForeignKey(
        'contratos.Contrato',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='notificaciones',
        verbose_name='Contrato vinculado',
    )
    tipo = models.CharField(
        max_length=40,
        choices=TipoActuacion.choices,
        default=TipoActuacion.NOTIFICACION,
        verbose_name='Tipo de notificación',
    )
    texto = models.TextField(verbose_name='Mensaje')
    clave_evento = models.CharField(
        max_length=100,
        blank=True,
        default='',
        db_index=True,
        verbose_name='Clave del evento',
        help_text='Evita repetir una notificación del mismo evento para el mismo destinatario.',
    )
    leida = models.BooleanField(default=False, db_index=True, verbose_name='Leída')
    created_at = models.DateTimeField(auto_now_add=True, db_index=True, verbose_name='Fecha de emisión')

    class Meta:
        db_table = 'notificaciones'
        verbose_name = 'Notificación'
        verbose_name_plural = 'Notificaciones'
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(ticket__isnull=False, contrato__isnull=True)
                    | models.Q(ticket__isnull=True, contrato__isnull=False)
                ),
                name='notificacion_con_un_solo_destino',
            ),
            models.UniqueConstraint(
                fields=['usuario', 'contrato', 'clave_evento'],
                condition=~models.Q(clave_evento=''),
                name='notificacion_contrato_evento_unico',
            ),
        ]

    def __str__(self):
        destino = self.ticket.codigo if self.ticket_id else self.contrato.codigo
        return f"Notificación para {self.usuario.email} ({destino})"



class BorradorTicket(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='borradores_tickets',
        verbose_name='Usuario creador',
    )
    datos = models.JSONField(default=dict, verbose_name='Datos del formulario')
    version = models.PositiveIntegerField(default=1, verbose_name='Versión de concurrencia')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de creación')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Última actualización')

    class Meta:
        db_table = 'ticket_borradores'
        verbose_name = 'Borrador de Ticket'
        verbose_name_plural = 'Borradores de Tickets'
        ordering = ['-updated_at']

    def __str__(self):
        return f"Borrador {self.id} (v{self.version}) - {self.usuario.email}"


class FotoBorrador(models.Model):
    borrador = models.ForeignKey(
        BorradorTicket,
        on_delete=models.CASCADE,
        related_name='fotos',
        verbose_name='Borrador',
    )
    nombre_original = models.CharField(max_length=255, verbose_name='Nombre original')
    tamano = models.BigIntegerField(default=0, verbose_name='Tamaño')
    orden = models.PositiveIntegerField(default=0, verbose_name='Orden')
    archivo = models.FileField(upload_to='borradores/%Y/%m/', verbose_name='Archivo')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'ticket_borrador_fotos'
        ordering = ['orden', 'id']


class AdjuntoBorrador(models.Model):
    borrador = models.ForeignKey(
        BorradorTicket,
        on_delete=models.CASCADE,
        related_name='adjuntos',
        verbose_name='Borrador',
    )
    nombre_original = models.CharField(max_length=255, verbose_name='Nombre original')
    tamano = models.BigIntegerField(default=0, verbose_name='Tamaño')
    tipo = models.CharField(max_length=100, default='application/octet-stream', verbose_name='Tipo MIME')
    orden = models.PositiveIntegerField(default=0, verbose_name='Orden')
    archivo = models.FileField(upload_to='borradores/%Y/%m/', verbose_name='Archivo')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'ticket_borrador_adjuntos'
        ordering = ['orden', 'id']
