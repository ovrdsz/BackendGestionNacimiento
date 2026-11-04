from django.conf import settings
from django.db import models


class Empresa(models.Model):
    rut = models.CharField(
        max_length=12,
        unique=True,
        verbose_name="RUT de la empresa",
        help_text="Formato: 12345678-9",
    )
    nombre = models.CharField(max_length=200, verbose_name="Razón social / Nombre")
    email_contacto = models.EmailField(max_length=150, blank=True, null=True, verbose_name="Correo de contacto")
    telefono = models.CharField(max_length=30, blank=True, null=True, verbose_name="Teléfono")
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


class Supervisor(models.Model):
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
    nombre = models.CharField(max_length=250, verbose_name="Nombre del contrato")
    empresa = models.ForeignKey(
        Empresa,
        on_delete=models.CASCADE,
        related_name="contratos",
        verbose_name="Empresa contratista",
    )
    supervisor = models.ForeignKey(
        Supervisor,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="contratos",
        verbose_name="Supervisor asignado",
    )
    fecha_inicio = models.DateField(verbose_name="Fecha de inicio")
    fecha_termino = models.DateField(verbose_name="Fecha de término")
    dias_respuesta_ticket = models.PositiveIntegerField(
        default=5,
        verbose_name="Días de respuesta a ticket",
        help_text="Plazo estándar contractual en días hábiles para responder observaciones",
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

    @property
    def es_vigente(self) -> bool:
        from django.utils import timezone
        hoy = timezone.localdate()
        return bool(self.activo and self.fecha_inicio <= hoy <= self.fecha_termino)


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

