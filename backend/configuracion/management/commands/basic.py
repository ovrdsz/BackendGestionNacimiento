from django.core.management.base import BaseCommand
from django.db import transaction

from configuracion.models import Area, Prioridad
from usuarios.models import RolUsuario, Usuario

AREAS = [
    ("Obras Municipales", "Dirección de Obras y Construcción Urbana"),
    ("SECPLAN", "Secretaría Comunal de Planificación"),
    ("Aseo y Ornato", "Gestión de residuos, áreas verdes y limpieza"),
    ("Medio Ambiente", "Fiscalización ambiental y ordenanzas"),
    ("Tránsito", "Señalética y vialidad comunal"),
    ("Finanzas", "Dirección de Administración y Finanzas"),
]

PRIORIDADES = [
    {"nombre": "Urgente", "dias_habiles": 1, "orden": 1},
    {"nombre": "Muy alta", "dias_habiles": 2, "orden": 2},
    {"nombre": "Alta", "dias_habiles": 3, "orden": 3},
    {"nombre": "Normal", "dias_habiles": 5, "orden": 4},
    {"nombre": "Baja", "dias_habiles": 10, "orden": 5},
]


class Command(BaseCommand):
    help = "Crea el administrador, las áreas y las prioridades iniciales sin borrar datos existentes."

    @transaction.atomic
    def handle(self, *args, **options):
        if Usuario.objects.filter(email__iexact="admin@nacimiento.cl").exists():
            self.stdout.write("  - El administrador ya existe; se conserva.")
        else:
            Usuario.objects.create_superuser(
                email="admin@nacimiento.cl",
                password="admin1234",
                nombre="Administrador General",
                rut="11.111.111-1",
                rol=RolUsuario.ADMINISTRADOR,
                puede_dar_conformidad=True,
                puede_reabrir=True,
            )
            self.stdout.write("  - Administrador creado: admin@nacimiento.cl")

        for nombre, descripcion in AREAS:
            _, creada = Area.objects.get_or_create(
                nombre=nombre,
                defaults={"descripcion": descripcion},
            )
            if creada:
                self.stdout.write(f"  - Área '{nombre}' creada.")

        for datos in PRIORIDADES:
            _, creada = Prioridad.objects.get_or_create(
                nombre=datos["nombre"],
                defaults={
                    "dias_habiles": datos["dias_habiles"],
                    "orden": datos["orden"],
                },
            )
            if creada:
                self.stdout.write(f"  - Prioridad '{datos['nombre']}' creada.")

        self.stdout.write(
            self.style.SUCCESS(
                "Datos iniciales listos. Cambia la contraseña del administrador al primer ingreso."
            )
        )
