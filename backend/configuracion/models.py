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


class Feriado(models.Model):
    fecha = models.DateField(unique=True, verbose_name="Fecha del feriado")
    descripcion = models.CharField(max_length=150, blank=True, null=True, verbose_name="Motivo / Descripción")

    class Meta:
        db_table = "feriados"
        verbose_name = "Feriado"
        verbose_name_plural = "Feriados"
        ordering = ["fecha"]

    def __str__(self):
        return f"{self.fecha} - {self.descripcion or 'Feriado'}"


class DestinatarioNotificacion(models.Model):
    nombre = models.CharField(max_length=150, verbose_name="Nombre")
    correo = models.EmailField(unique=True, verbose_name="Correo electrónico")
    activo = models.BooleanField(default=True, verbose_name="Activo")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Fecha de creación")

    class Meta:
        db_table = "destinatarios_notificacion"
        verbose_name = "Destinatario de Notificación"
        verbose_name_plural = "Destinatarios de Notificación"
        ordering = ["nombre"]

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
