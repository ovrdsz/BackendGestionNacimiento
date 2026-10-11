from django.core.management.base import BaseCommand
from django.utils import timezone
from datetime import timedelta

from usuarios.models import RolUsuario, Usuario
from configuracion.models import Area, Prioridad, ParametroSistema
from contratos.models import Empresa, Contrato, OrdenCompra, Supervisor, EstadoOrdenCompra


class Command(BaseCommand):
    help = "Puebla la base de datos con los catálogos y datos iniciales de la Municipalidad de Nacimiento"

    def handle(self, *args, **options):
        self.stdout.write(self.style.NOTICE("Iniciando carga de datos iniciales..."))

        # 1. Prioridades según Informe de Requerimientos
        prioridades_data = [
            {"nombre": "Urgente", "dias_habiles": 1, "orden": 1},
            {"nombre": "Muy alta", "dias_habiles": 2, "orden": 2},
            {"nombre": "Alta", "dias_habiles": 3, "orden": 3},
            {"nombre": "Normal", "dias_habiles": 5, "orden": 4},
            {"nombre": "Baja", "dias_habiles": 10, "orden": 5},
        ]
        for p in prioridades_data:
            obj, created = Prioridad.objects.update_or_create(
                nombre=p["nombre"],
                defaults={"dias_habiles": p["dias_habiles"], "orden": p["orden"], "activo": True},
            )
            accion = "creada" if created else "actualizada"
            self.stdout.write(f"  - Prioridad '{obj.nombre}' {accion}.")

        # 2. Áreas Municipales
        areas_data = [
            {"nombre": "Obras Municipales", "descripcion": "Dirección de Obras y Construcción Urbana"},
            {"nombre": "Aseo y Ornato", "descripcion": "Gestión de residuos, áreas verdes y limpieza"},
            {"nombre": "Medio Ambiente", "descripcion": "Fiscalización ambiental y ordenanzas"},
            {"nombre": "Tránsito y Transporte", "descripcion": "Señalética y vialidad comunal"},
        ]
        for a in areas_data:
            obj, created = Area.objects.update_or_create(
                nombre=a["nombre"],
                defaults={"descripcion": a["descripcion"], "activo": True},
            )
            accion = "creada" if created else "actualizada"
            self.stdout.write(f"  - Área '{obj.nombre}' {accion}.")

        # 3. Parámetros del Sistema
        ParametroSistema.objects.update_or_create(
            clave="FRECUENCIA_RECORDATORIO_DIAS",
            defaults={"valor": "1", "descripcion": "Días de frecuencia para emitir recordatorios de tickets vencidos"},
        )
        ParametroSistema.objects.update_or_create(
            clave="HORA_CORTE_DIAS_HABILES",
            defaults={"valor": "17:30", "descripcion": "Hora oficial de corte para cómputo de días hábiles"},
        )

        # 4. Superusuario y usuarios base
        admin_user, created = Usuario.objects.get_or_create(
            email="admin@nacimiento.cl",
            defaults={
                "nombre": "Administrador General",
                "rut": "11111111-1",
                "rol": RolUsuario.ADMINISTRADOR,
                "puede_dar_conformidad": True,
                "puede_reabrir": True,
                "is_staff": True,
                "is_superuser": True,
            },
        )
        if created:
            admin_user.set_password("admin1234")
            admin_user.save()
            self.stdout.write(self.style.SUCCESS("  - Superusuario 'admin@nacimiento.cl' creado (clave: admin1234)."))

        # Usuario Director Municipal
        director_user, created = Usuario.objects.get_or_create(
            email="director.obras@nacimiento.cl",
            defaults={
                "nombre": "Director Obras",
                "rut": "22222222-2",
                "rol": RolUsuario.DIRECTOR,
                "puede_dar_conformidad": True,
                "puede_reabrir": True,
                "is_staff": True,
            },
        )
        if created:
            director_user.set_password("director1234")
            director_user.save()
            self.stdout.write(self.style.SUCCESS("  - Director 'director.obras@nacimiento.cl' creado."))

        # 5. Empresa de prueba
        empresa, created = Empresa.objects.update_or_create(
            rut="76123456-7",
            defaults={
                "nombre": "Constructora Biobío SpA",
                "email_contacto": "contacto@biobio.cl",
                "telefono": "+56912345678",
                "activo": True,
            },
        )

        # 6. Supervisor asociado a la empresa
        sup_user, created = Usuario.objects.get_or_create(
            email="supervisor@biobio.cl",
            defaults={
                "nombre": "Carlos Supervisor",
                "rut": "33333333-3",
                "rol": RolUsuario.SUPERVISOR_EMPRESA,
                "puede_dar_conformidad": False,
                "puede_reabrir": False,
            },
        )
        if created:
            sup_user.set_password("supervisor1234")
            sup_user.save()

        area_obras = Area.objects.filter(nombre="Obras Municipales").first()
        Supervisor.objects.update_or_create(
            usuario=sup_user,
            defaults={"empresa": empresa, "area": area_obras, "telefono": "+56987654321", "activo": True},
        )

        # 7. Contrato y Órdenes de Compra
        hoy = timezone.now().date()
        contrato, created = Contrato.objects.update_or_create(
            codigo="CT-2026-001",
            defaults={
                "nombre": "Mantención de Vías Urbanas y Veredas",
                "empresa": empresa,
                "fecha_inicio": hoy - timedelta(days=60),
                "fecha_termino": hoy + timedelta(days=300),
                "dias_respuesta_ticket": 5,
                "activo": True,
            },
        )

        OrdenCompra.objects.update_or_create(
            contrato=contrato,
            codigo="OC-2026-8841",
            defaults={
                "monto": 14500000,
                "fecha": hoy - timedelta(days=30),
                "estado": EstadoOrdenCompra.EMITIDA,
            },
        )

        self.stdout.write(self.style.SUCCESS("Datos iniciales poblados correctamente."))

