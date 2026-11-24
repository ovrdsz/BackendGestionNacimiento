from django.conf import settings
from django.db import models


class AccionAuditoria(models.TextChoices):
    INICIO_SESION = 'inicio_sesion', 'Inició sesión'
    CIERRE_SESION = 'cierre_sesion', 'Cerró sesión'
    VER_TICKET = 'ver_ticket', 'Abrió un ticket'
    VER_TICKET_PUBLICO = 'ver_ticket_publico', 'Consultó un ticket por enlace público'
    CREAR_TICKET = 'crear_ticket', 'Creó un ticket'
    MODIFICAR_TICKET = 'modificar_ticket', 'Modificó un ticket'
    REGISTRAR_ACTUACION = 'registrar_actuacion', 'Registró una actuación en un ticket'
    CONFORMIDAD = 'conformidad', 'Dio conformidad a un ticket'
    CERRAR_TICKET = 'cerrar_ticket', 'Cerró un ticket'
    REABRIR_TICKET = 'reabrir_ticket', 'Reabrió un ticket'
    GENERAR_ENLACE = 'generar_enlace', 'Generó un enlace de consulta'
    CREAR = 'crear', 'Creó un registro'
    MODIFICAR = 'modificar', 'Modificó un registro'
    ELIMINAR = 'eliminar', 'Eliminó un registro'
    EXPORTAR = 'exportar', 'Exportó la auditoría'


class RegistroAuditoria(models.Model):
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='registros_auditoria',
        verbose_name='Usuario',
    )
    usuario_nombre = models.CharField(
        max_length=150,
        blank=True,
        default='',
        verbose_name='Nombre del usuario',
        help_text='Se conserva aunque la cuenta se elimine.',
    )
    usuario_rol = models.CharField(
        max_length=30,
        blank=True,
        default='',
        verbose_name='Rol del usuario',
    )
    accion = models.CharField(
        max_length=40,
        choices=AccionAuditoria.choices,
        db_index=True,
        verbose_name='Acción',
    )
    entidad = models.CharField(
        max_length=80,
        blank=True,
        default='',
        verbose_name='Tipo de registro',
    )
    entidad_id = models.CharField(
        max_length=80,
        blank=True,
        default='',
        db_index=True,
        verbose_name='Identificador del registro',
    )
    detalle = models.CharField(
        max_length=500,
        blank=True,
        default='',
        verbose_name='Detalle',
    )
    metodo = models.CharField(max_length=10, blank=True, default='', verbose_name='Método HTTP')
    ruta = models.CharField(max_length=500, blank=True, default='', verbose_name='Ruta')
    estado_http = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        verbose_name='Código HTTP',
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True, verbose_name='Fecha y hora')

    class Meta:
        db_table = 'auditoria_registros'
        verbose_name = 'Registro de auditoría'
        verbose_name_plural = 'Registros de auditoría'
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['entidad', 'entidad_id']),
        ]

    def __str__(self):
        return (
            f'{self.created_at:%Y-%m-%d %H:%M} · '
            f'{self.usuario_nombre or "Sistema"} · {self.get_accion_display()}'
        )
