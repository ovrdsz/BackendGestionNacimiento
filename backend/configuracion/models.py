from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class Area(models.Model):
    nombre = models.CharField(max_length=150, unique=True, verbose_name="Nombre del área")
    descripcion = models.TextField(blank=True, null=True, verbose_name="Descripción")
    activo = models.BooleanField(default=True, verbose_name="Activo")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Fecha de creación")

    class Meta:
        db_table = "areas"
        verbose_name = "Área"
        verbose_name_plural = "Áreas"
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class Prioridad(models.Model):
    nombre = models.CharField(
        max_length=40,
        unique=True,
        verbose_name="Nombre de prioridad",
        help_text="Urgente, Muy alta, Alta, Normal, Baja",
    )
    dias_habiles = models.PositiveIntegerField(
        verbose_name="Días hábiles",
        help_text="Plazo estándar asignado en días hábiles (ej. Urgente: 1, Normal: 5)",
        validators=[MinValueValidator(1)],
    )
    orden = models.PositiveIntegerField(
        default=0,
        verbose_name="Orden de prioridad",
        help_text="1 = más prioritario",
    )
    activo = models.BooleanField(default=True, verbose_name="Activo")

    class Meta:
        db_table = "prioridades"
        verbose_name = "Prioridad"
        verbose_name_plural = "Prioridades"
        ordering = ["orden", "dias_habiles"]

    def __str__(self):
        return f"{self.nombre} ({self.dias_habiles} días hábiles)"


class DestinatarioNotificacion(models.Model):
    nombre = models.CharField(max_length=150, verbose_name="Nombre")
    correo = models.EmailField(unique=True, verbose_name="Correo electrónico")
    area = models.ForeignKey(
        Area,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="destinatarios_notificacion",
        verbose_name="Área",
    )
    empresa = models.ForeignKey(
        "contratos.Empresa",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="destinatarios_notificacion",
        verbose_name="Empresa",
    )
    activo = models.BooleanField(default=True, verbose_name="Activo")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Fecha de creación")

    class Meta:
        db_table = "destinatarios_notificacion"
        verbose_name = "Destinatario de Notificación"
        verbose_name_plural = "Destinatarios de Notificación"
        ordering = ["nombre"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(area__isnull=False, empresa__isnull=False),
                name="destinatario_un_solo_alcance",
            ),
        ]

    def __str__(self):
        return f"{self.nombre} <{self.correo}>"


class ParametroSistema(models.Model):
    clave = models.CharField(max_length=80, primary_key=True, verbose_name="Clave")
    valor = models.TextField(verbose_name="Valor")
    descripcion = models.CharField(max_length=250, blank=True, null=True, verbose_name="Descripción")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Última actualización")

    class Meta:
        db_table = "parametros_sistema"
        verbose_name = "Parámetro del Sistema"
        verbose_name_plural = "Parámetros del Sistema"

    def __str__(self):
        return f"{self.clave} = {self.valor[:30]}"


class CorreoPendiente(models.Model):
    destinatarios = models.JSONField(default=list, verbose_name="Destinatarios")
    asunto = models.CharField(max_length=255, verbose_name="Asunto")
    cuerpo = models.TextField(verbose_name="Cuerpo")
    titulo = models.CharField(max_length=150, default="Aviso de la plataforma", verbose_name="Título")
    copia_oculta = models.BooleanField(default=True, verbose_name="Enviar en copia oculta")
    creado_en = models.DateTimeField(auto_now_add=True, db_index=True, verbose_name="Fecha de creación")
    intentos = models.PositiveSmallIntegerField(default=0, verbose_name="Intentos de envío")
    proximo_intento = models.DateTimeField(null=True, blank=True, db_index=True, verbose_name="Próximo intento")
    enviado_en = models.DateTimeField(null=True, blank=True, db_index=True, verbose_name="Enviado en")
    ultimo_error = models.TextField(blank=True, default="", verbose_name="Último error")

    class Meta:
        db_table = "correos_pendientes"
        verbose_name = "Correo pendiente"
        verbose_name_plural = "Correos pendientes"
        ordering = ["creado_en"]

    def __str__(self):
        return self.asunto


class RegistroConfiguracion(models.Model):
    clave = models.CharField(max_length=80, db_index=True, verbose_name="Clave")
    valor_anterior = models.TextField(blank=True, default="", verbose_name="Valor anterior")
    valor_nuevo = models.TextField(blank=True, default="", verbose_name="Valor nuevo")
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cambios_configuracion",
        verbose_name="Usuario",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True, verbose_name="Fecha del cambio")

    class Meta:
        db_table = "registros_configuracion"
        verbose_name = "Registro de configuración"
        verbose_name_plural = "Registros de configuración"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.clave}: {self.valor_anterior} → {self.valor_nuevo}"
