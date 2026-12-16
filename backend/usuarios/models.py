from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models


class RolUsuario(models.TextChoices):
    ADMINISTRADOR = 'administrador', 'Administrador'
    DIRECTOR = 'director', 'Director'
    USUARIO_MUNICIPAL = 'usuario_municipal', 'Usuario Municipal'
    SUPERVISOR_EMPRESA = 'supervisor_empresa', 'Supervisor de Empresa'


def validar_areas_usuario(rol, areas):
    if rol == RolUsuario.SUPERVISOR_EMPRESA and areas:
        raise ValidationError({'area': 'Los supervisores se vinculan a una empresa, no a un área municipal.'})
    if rol == RolUsuario.USUARIO_MUNICIPAL and not areas:
        raise ValidationError({'area': 'Selecciona al menos un área para el usuario municipal.'})
    if any(not area.activo for area in areas):
        raise ValidationError({'area': 'Selecciona áreas municipales activas.'})


class UsuarioManager(BaseUserManager):
    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError('El correo electrónico es obligatorio')
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('rol', RolUsuario.ADMINISTRADOR)
        extra_fields.setdefault('puede_dar_conformidad', True)
        extra_fields.setdefault('puede_reabrir', True)

        if extra_fields.get('is_staff') is not True:
            raise ValueError('El superusuario debe tener is_staff=True.')
        if extra_fields.get('is_superuser') is not True:
            raise ValueError('El superusuario debe tener is_superuser=True.')

        return self.create_user(email, password, **extra_fields)


class Usuario(AbstractBaseUser, PermissionsMixin):
    rut = models.CharField(
        max_length=12,
        unique=True,
        null=True,
        blank=True,
        verbose_name='RUT',
        help_text='RUT institucional o personal, ej. 12345678-9',
    )
    nombre = models.CharField(max_length=150, verbose_name='Nombre completo')
    email = models.EmailField(max_length=150, unique=True, verbose_name='Correo electrónico')
    rol = models.CharField(
        max_length=30,
        choices=RolUsuario.choices,
        default=RolUsuario.USUARIO_MUNICIPAL,
        verbose_name='Rol',
    )
    area = models.ForeignKey(
        'configuracion.Area',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='usuarios',
        verbose_name='Área municipal principal',
        help_text='Área histórica; se conserva para datos anteriores.',
    )
    areas = models.ManyToManyField(
        'configuracion.Area',
        blank=True,
        related_name='usuarios_asignados',
        verbose_name='Áreas municipales',
    )
    puede_dar_conformidad = models.BooleanField(
        default=False,
        verbose_name='Puede dar conformidad y cerrar tickets',
        help_text='Atribución formal requerida para visar subsanaciones y cerrar tickets',
    )
    puede_reabrir = models.BooleanField(
        default=False,
        verbose_name='Puede reabrir tickets cerrados',
        help_text='Atribución formal requerida para reabrir tickets cerrados',
    )
    puede_modificar_contratos = models.BooleanField(
        default=False,
        verbose_name='Puede administrar contratos y órdenes de compra',
        help_text='Permite crear y modificar contratos y órdenes de compra.',
    )
    is_active = models.BooleanField(default=True, verbose_name='Activo')
    is_staff = models.BooleanField(default=False, verbose_name='Es staff (Acceso al panel de administración)')
    intentos_login_fallidos = models.PositiveSmallIntegerField(
        default=0,
        verbose_name='Intentos de inicio de sesión fallidos',
    )
    bloqueo_login_hasta = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='Bloqueo de inicio de sesión hasta',
    )
    ultima_recuperacion = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='Última solicitud de recuperación',
    )
    sesion_id = models.UUIDField(
        null=True,
        blank=True,
        editable=False,
        verbose_name='Identificador de la sesión activa',
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Fecha de registro')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Última actualización')

    objects = UsuarioManager()

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['nombre']

    class Meta:
        db_table = 'usuarios'
        verbose_name = 'Usuario'
        verbose_name_plural = 'Usuarios'
        ordering = ['nombre']

    def __str__(self):
        return f"{self.nombre} ({self.get_rol_display()}) - {self.email}"

    def save(self, *args, **kwargs):
        from .rut import normalizar_rut
        if self.rut:
            self.rut = normalizar_rut(self.rut)
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        areas = list(self.areas.all()) if self.pk else []
        if self.area_id and self.area not in areas:
            areas.append(self.area)
        validar_areas_usuario(self.rol, areas)

    def ids_areas(self):
        """Áreas asignadas, incluyendo la histórica para registros previos."""
        ids = set(self.areas.values_list('pk', flat=True))
        if self.area_id:
            ids.add(self.area_id)
        return ids

    def areas_activas(self):
        areas = list(self.areas.filter(activo=True))
        if self.area_id and self.area.activo and self.area not in areas:
            areas.append(self.area)
        return areas

    @property
    def supervisor_perfil(self):
        try:
            return self.perfil_supervisor
        except Exception:
            return None

    @property
    def empresa_asignada(self):
        perfil = self.supervisor_perfil
        return perfil.empresa if perfil else None

