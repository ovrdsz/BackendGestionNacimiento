from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


class Empresa(models.Model):
    MENSAJE_SIN_SUPERVISORES = 'La empresa no cuenta con supervisores activos con una cuenta habilitada para recibir y responder la observación. Puedes guardarla como borrador.'
    rut = models.CharField(
        max_length=12,
        unique=True,
        verbose_name="RUT de la empresa",
        help_text="Formato: 12345678-9",
    )
    nombre = models.CharField(max_length=200, verbose_name="Razón social / Nombre")
    email_contacto = models.EmailField(max_length=150, blank=True, null=True, verbose_name="Correo de contacto")
    telefono = models.CharField(max_length=30, blank=True, null=True, verbose_name="Teléfono")
    direccion_comercial = models.CharField(max_length=250, blank=True, null=True, verbose_name="Dirección comercial")
    direccion_base = models.CharField(max_length=250, blank=True, null=True, verbose_name="Dirección base Nacimiento")
    contacto_administrador_nombre = models.CharField(max_length=150, blank=True, null=True, verbose_name="Administrador de contrato / jefe zonal")
    contacto_administrador_correo = models.EmailField(max_length=150, blank=True, null=True, verbose_name="Correo del administrador de contrato / jefe zonal")
    contacto_administrador_telefono = models.CharField(max_length=30, blank=True, null=True, verbose_name="Teléfono del administrador de contrato / jefe zonal")
    contacto_supervisor_nombre = models.CharField(max_length=150, blank=True, null=True, verbose_name="Supervisor (contraparte local)")
    contacto_supervisor_correo = models.EmailField(max_length=150, blank=True, null=True, verbose_name="Correo del supervisor (contraparte local)")
    contacto_supervisor_telefono = models.CharField(max_length=30, blank=True, null=True, verbose_name="Teléfono del supervisor (contraparte local)")
    activo = models.BooleanField(default=True, verbose_name="Activo")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Fecha de registro")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Última actualización")

    class Meta:
        db_table = "empresas"
        verbose_name = "Empresa"
        verbose_name_plural = "Empresas"
        ordering = ["nombre"]

    def __str__(self):
        return f"{self.nombre} ({self.rut})"

    def save(self, *args, **kwargs):
        from usuarios.rut import normalizar_rut
        self.rut = normalizar_rut(self.rut)
        super().save(*args, **kwargs)

    @property
    def supervisores_activos(self):
        return Supervisor.habilitados().filter(empresa_id=self.pk).select_related('usuario').order_by('usuario__nombre', 'pk')


class Supervisor(models.Model):
    @classmethod
    def habilitados(cls):
        from usuarios.models import RolUsuario
        return cls.objects.filter(
            activo=True, usuario__is_active=True, usuario__rol=RolUsuario.SUPERVISOR_EMPRESA,
        )

    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="perfil_supervisor",
        verbose_name="Usuario de acceso",
    )
    empresa = models.ForeignKey(
        Empresa,
        on_delete=models.CASCADE,
        related_name="supervisores",
        verbose_name="Empresa",
    )
    area = models.ForeignKey(
        "configuracion.Area",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="supervisores",
        verbose_name="Área habitual de desempeño",
    )
    telefono = models.CharField(max_length=30, blank=True, null=True, verbose_name="Teléfono en terreno")
    activo = models.BooleanField(default=True, verbose_name="Activo")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Fecha de registro")

    class Meta:
        db_table = "supervisores"
        verbose_name = "Supervisor de Empresa"
        verbose_name_plural = "Supervisores de Empresa"
        ordering = ["usuario__nombre"]

    def __str__(self):
        return f"{self.usuario.nombre} - {self.empresa.nombre}"


class Contrato(models.Model):
    codigo = models.CharField(
        max_length=50,
        unique=True,
        verbose_name="Código del contrato",
        help_text="Ej. CT-2026-001",
    )
    id_licitacion = models.CharField(
        max_length=100,
        blank=True,
        default="",
        verbose_name="ID de licitación",
    )
    nombre = models.CharField(max_length=250, verbose_name="Nombre del contrato")
    empresa = models.ForeignKey(
        Empresa,
        on_delete=models.CASCADE,
        related_name="contratos",
        verbose_name="Empresa contratista",
    )
    fecha_inicio = models.DateField(verbose_name="Fecha de inicio")
    fecha_termino = models.DateField(verbose_name="Fecha de término")
    monto_actual = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
        verbose_name="Monto actualizado",
        help_text="Monto vigente del contrato, actualizado por reajustes o modificaciones.",
    )
    dias_respuesta_ticket = models.PositiveIntegerField(
        default=5,
        verbose_name="Plazo referencial de respuesta (días hábiles)",
        help_text="Dato informativo. El vencimiento de cada ticket se calcula desde su prioridad.",
    )
    activo = models.BooleanField(default=True, verbose_name="Activo")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Fecha de registro")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Última actualización")

    class Meta:
        db_table = "contratos"
        verbose_name = "Contrato"
        verbose_name_plural = "Contratos"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["fecha_inicio", "fecha_termino"]),
        ]

    def __str__(self):
        return f"{self.codigo} - {self.nombre}"

    def clean(self):
        super().clean()
        if not self.fecha_inicio or not self.fecha_termino or not self.empresa_id:
            return
        if self.fecha_termino < self.fecha_inicio:
            raise ValidationError({'fecha_termino': 'La fecha de término no puede ser anterior a la de inicio.'})
        anterior = type(self).objects.filter(pk=self.pk).first() if self.pk else None
        if anterior:
            for campo in ('codigo', 'nombre', 'empresa_id', 'fecha_inicio', 'dias_respuesta_ticket', 'activo'):
                if getattr(self, campo) != getattr(anterior, campo):
                    raise ValidationError({campo.removesuffix('_id'): 'En un contrato registrado solo se permite extender la fecha de término y actualizar el ID de licitación o el monto.'})
            if self.fecha_termino < anterior.fecha_termino:
                raise ValidationError({'fecha_termino': 'La prórroga no puede reducir la fecha de término vigente.'})
        otros = type(self).objects.filter(empresa_id=self.empresa_id, activo=True).exclude(pk=self.pk)
        if anterior is None and otros.filter(fecha_termino__gte=timezone.localdate()).exists():
            raise ValidationError({'empresa': 'La empresa ya cuenta con un contrato vigente o pendiente. Registra el siguiente cuando el anterior haya finalizado.'})
        if self.activo and otros.filter(fecha_inicio__lte=self.fecha_termino, fecha_termino__gte=self.fecha_inicio).exists():
            raise ValidationError({'fecha_termino': 'Las fechas se superponen con otro contrato de esta empresa.'})

    @property
    def es_vigente(self) -> bool:
        from django.utils import timezone
        hoy = timezone.localdate()
        return bool(self.activo and self.fecha_inicio <= hoy <= self.fecha_termino)


class HistorialMontoContrato(models.Model):
    contrato = models.ForeignKey(
        Contrato,
        on_delete=models.CASCADE,
        related_name="historial_montos",
        verbose_name="Contrato",
    )
    monto_anterior = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name="Monto anterior",
    )
    monto_nuevo = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        verbose_name="Monto nuevo",
    )
    motivo = models.CharField(max_length=300, blank=True, default="", verbose_name="Motivo del cambio")
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cambios_monto_contrato",
        verbose_name="Usuario",
    )
    creado_en = models.DateTimeField(auto_now_add=True, verbose_name="Fecha del cambio")

    class Meta:
        db_table = "contrato_historial_montos"
        verbose_name = "Historial de monto de contrato"
        verbose_name_plural = "Historial de montos de contratos"
        ordering = ["-creado_en", "-id"]

    def __str__(self):
        return f"{self.contrato.codigo}: ${self.monto_anterior} → ${self.monto_nuevo}"


class EstadoOrdenCompra(models.TextChoices):
    EMITIDA = "EMITIDA", "Emitida"
    EN_PROCESO = "EN_PROCESO", "En Proceso"
    COMPLETADA = "COMPLETADA", "Completada"


class OrdenCompra(models.Model):
    contrato = models.ForeignKey(
        Contrato,
        on_delete=models.CASCADE,
        related_name="ordenes_compra",
        verbose_name="Contrato vinculado",
    )
    codigo = models.CharField(max_length=60, verbose_name="Código de la orden de compra")
    monto = models.DecimalField(max_digits=14, decimal_places=2, verbose_name="Monto ($)")
    fecha = models.DateField(verbose_name="Fecha de emisión")
    estado = models.CharField(
        max_length=20,
        choices=EstadoOrdenCompra.choices,
        default=EstadoOrdenCompra.EMITIDA,
        verbose_name="Estado",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Fecha de registro")

    class Meta:
        db_table = "ordenes_compra"
        verbose_name = "Orden de Compra"
        verbose_name_plural = "Órdenes de Compra"
        unique_together = [("contrato", "codigo")]
        ordering = ["-fecha"]

    def __str__(self):
        return f"{self.codigo} - ${self.monto:,.0f} ({self.contrato.codigo})"

