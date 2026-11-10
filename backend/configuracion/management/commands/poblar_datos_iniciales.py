from django.core.management.base import BaseCommand
from django.utils import timezone
from datetime import timedelta, date

from usuarios.models import RolUsuario, Usuario
from configuracion.models import Area, Prioridad, Feriado, ParametroSistema
from contratos.models import Empresa, Contrato, OrdenCompra, Supervisor, EstadoOrdenCompra
from tickets.models import (
    Ticket,
    TicketActuacion,
    TicketParticipante,
    EstadoTicket,
    TipoActuacion,
    RolParticipante,
)
from tickets.servicios import calcular_fecha_vencimiento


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
        prioridades_dict = {}
        for p in prioridades_data:
            obj, _ = Prioridad.objects.update_or_create(
                nombre=p["nombre"],
                defaults={"dias_habiles": p["dias_habiles"], "orden": p["orden"], "activo": True},
            )
            prioridades_dict[obj.nombre] = obj
            self.stdout.write(f"  - Prioridad '{obj.nombre}' lista.")

        # 2. Áreas Municipales
        areas_data = [
            {"nombre": "Obras Municipales", "descripcion": "Dirección de Obras y Construcción Urbana"},
            {"nombre": "SECPLAN", "descripcion": "Secretaría Comunal de Planificación"},
            {"nombre": "Aseo y Ornato", "descripcion": "Gestión de residuos, áreas verdes y limpieza"},
            {"nombre": "Medio Ambiente", "descripcion": "Fiscalización ambiental y ordenanzas"},
            {"nombre": "Tránsito", "descripcion": "Señalética y vialidad comunal"},
            {"nombre": "Finanzas", "descripcion": "Dirección de Administración y Finanzas"},
        ]
        areas_dict = {}
        for a in areas_data:
            obj, _ = Area.objects.update_or_create(
                nombre=a["nombre"],
                defaults={"descripcion": a["descripcion"], "activo": True},
            )
            areas_dict[obj.nombre] = obj
            self.stdout.write(f"  - Área '{obj.nombre}' lista.")

        # 3. Feriados legales base
        feriados_base = [
            (date(2026, 1, 1), "Año Nuevo"),
            (date(2026, 4, 3), "Viernes Santo"),
            (date(2026, 4, 4), "Sábado Santo"),
            (date(2026, 5, 1), "Día del Trabajo"),
            (date(2026, 5, 21), "Día de las Glorias Navales"),
            (date(2026, 9, 18), "Independencia Nacional"),
            (date(2026, 9, 19), "Día de las Glorias del Ejército"),
            (date(2026, 10, 12), "Encuentro de Dos Mundos"),
            (date(2026, 10, 31), "Día Nacional de las Iglesias Evangélicas"),
            (date(2026, 11, 1), "Día de Todos los Santos"),
            (date(2026, 12, 8), "Inmaculada Concepción"),
            (date(2026, 12, 25), "Navidad"),
        ]
        for f_fecha, f_motivo in feriados_base:
            Feriado.objects.update_or_create(fecha=f_fecha, defaults={"descripcion": f_motivo})

        # 4. Parámetros del Sistema
        ParametroSistema.objects.update_or_create(
            clave="FRECUENCIA_RECORDATORIO_DIAS",
            defaults={"valor": "1", "descripcion": "Días de frecuencia para emitir recordatorios de tickets vencidos"},
        )
        ParametroSistema.objects.update_or_create(
            clave="HORA_CORTE_DIAS_HABILES",
            defaults={"valor": "17:30", "descripcion": "Hora oficial de corte para cómputo de días hábiles"},
        )

        # 5. Usuarios del sistema
        admin_user, _ = Usuario.objects.get_or_create(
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
        admin_user.set_password("admin1234")
        admin_user.save()

        director_user, _ = Usuario.objects.get_or_create(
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
        director_user.set_password("director1234")
        if director_user.area_id is None:
            director_user.area = areas_dict["Obras Municipales"]
        director_user.save()

        carolina_user, _ = Usuario.objects.get_or_create(
            email="carolina.vega@nacimiento.cl",
            defaults={
                "nombre": "Carolina Vega",
                "rut": "12.345.678-9",
                "rol": RolUsuario.USUARIO_MUNICIPAL,
                "puede_dar_conformidad": True,
                "puede_reabrir": False,
                "is_staff": True,
            },
        )
        carolina_user.set_password("carolina1234")
        if carolina_user.area_id is None:
            carolina_user.area = areas_dict["Obras Municipales"]
        carolina_user.save()

        jorge_user, _ = Usuario.objects.get_or_create(
            email="jorge.paredes@nacimiento.cl",
            defaults={
                "nombre": "Jorge Paredes",
                "rut": "13.456.789-0",
                "rol": RolUsuario.USUARIO_MUNICIPAL,
                "puede_dar_conformidad": False,
                "puede_reabrir": False,
                "is_staff": True,
            },
        )
        jorge_user.set_password("jorge1234")
        if jorge_user.area_id is None:
            jorge_user.area = areas_dict["Obras Municipales"]
        jorge_user.save()

        # 6. Empresas contratistas
        empresas_info = [
            ("76.123.456-7", "Constructora Los Andes SpA", "contacto@losandes.cl"),
            ("77.890.123-4", "Servicios Integrales Verde Sur SpA", "contacto@verdesur.cl"),
            ("78.456.789-0", "Pavimentos Urbanos Ltda.", "contacto@pavimentosurbanos.cl"),
            ("79.567.890-1", "Mantención Vial del Centro Ltda.", "contacto@mvcentro.cl"),
        ]
        empresas_dict = {}
        for rut_e, nombre_e, email_e in empresas_info:
            emp, _ = Empresa.objects.update_or_create(
                rut=rut_e,
                defaults={"nombre": nombre_e, "email_contacto": email_e, "activo": True},
            )
            empresas_dict[rut_e] = emp

        # 7. Supervisores de contratistas
        supervisores_info = [
            ("patricia.munoz@losandes.cl", "Patricia Muñoz", "9.876.543-2", "76.123.456-7"),
            ("carlos.herrera@pavimentosurbanos.cl", "Carlos Herrera", "9.123.456-7", "78.456.789-0"),
            ("andrea.rojas@verdesur.cl", "Andrea Rojas", "8.987.654-3", "77.890.123-4"),
            ("felipe.contreras@mvcentro.cl", "Felipe Contreras", "8.456.789-1", "79.567.890-1"),
        ]
        supervisores_dict = {}
        for mail_s, nom_s, rut_s, emp_rut in supervisores_info:
            u_sup, _ = Usuario.objects.get_or_create(
                email=mail_s,
                defaults={
                    "nombre": nom_s,
                    "rut": rut_s,
                    "rol": RolUsuario.SUPERVISOR_EMPRESA,
                    "puede_dar_conformidad": False,
                    "puede_reabrir": False,
                },
            )
            u_sup.set_password("supervisor1234")
            u_sup.save()

            sup_obj, _ = Supervisor.objects.update_or_create(
                usuario=u_sup,
                defaults={
                    "empresa": empresas_dict[emp_rut],
                    "area": areas_dict["Obras Municipales"],
                    "telefono": "+56911223344",
                    "activo": True,
                },
            )
            supervisores_dict[rut_s] = sup_obj

        # 8. Contratos y Órdenes de Compra
        hoy = timezone.localdate()
        contratos_data = [
            ("CT-2024-018", "Mantención de Vías Urbanas y Veredas", "76.123.456-7", 5, "9.876.543-2"),
            ("CT-2025-027", "Repavimentación Sector Central", "78.456.789-0", 3, "9.123.456-7"),
            ("CT-2025-031", "Conservación de Áreas Verdes y Ornato", "77.890.123-4", 5, "8.987.654-3"),
            ("CT-2026-001", "Demarcación y Señalética Comunal", "79.567.890-1", 2, "8.456.789-1"),
        ]
        contratos_dict = {}
        for c_cod, c_nom, c_emprut, c_dias, c_suprut in contratos_data:
            c_obj, _ = Contrato.objects.update_or_create(
                codigo=c_cod,
                defaults={
                    "nombre": c_nom,
                    "empresa": empresas_dict[c_emprut],
                    "supervisor": supervisores_dict.get(c_suprut),
                    "fecha_inicio": hoy - timedelta(days=180),
                    "fecha_termino": hoy + timedelta(days=180),
                    "dias_respuesta_ticket": c_dias,
                    "activo": True,
                },
            )
            contratos_dict[c_cod] = c_obj

            # Orden de compra asociada
            OrdenCompra.objects.update_or_create(
                contrato=c_obj,
                codigo=f"OC-{c_cod[3:]}-01",
                defaults={
                    "monto": 18500000,
                    "fecha": hoy - timedelta(days=90),
                    "estado": EstadoOrdenCompra.EMITIDA,
                },
            )

        # 9. Tickets de demostración
        demo_tickets = [
            {
                "codigo": "FIS-2026-0001",
                "numero": 1,
                "empresa": empresas_dict["76.123.456-7"],
                "area": areas_dict["Obras Municipales"],
                "supervisor": supervisores_dict["9.876.543-2"],
                "contrato": contratos_dict["CT-2024-018"],
                "prioridad": prioridades_dict["Normal"],
                "estado": EstadoTicket.ABIERTO,
                "descripcion": "Grieta de 3 metros en pavimento recién hormigonado en calle Los Copihues.",
                "dias_atras": 2,
                "sector": "Sector Estación",
                "direccion": "Calle Los Copihues 450",
            },
            {
                "codigo": "FIS-2026-0002",
                "numero": 2,
                "empresa": empresas_dict["78.456.789-0"],
                "area": areas_dict["Obras Municipales"],
                "supervisor": supervisores_dict["9.123.456-7"],
                "contrato": contratos_dict["CT-2025-027"],
                "prioridad": prioridades_dict["Urgente"],
                "estado": EstadoTicket.RESPONDIDO,
                "descripcion": "Falta señalización y barreras de contención en excavación profunda.",
                "dias_atras": 4,
                "sector": "Centro",
                "direccion": "Av. Julio Hemmelmann 120",
                "respuesta": "Se instalaron 6 balizas destellantes y vallas metálicas reglamentarias según registro adjunto.",
            },
            {
                "codigo": "FIS-2026-0003",
                "numero": 3,
                "empresa": empresas_dict["77.890.123-4"],
                "area": areas_dict["Aseo y Ornato"],
                "supervisor": supervisores_dict["8.987.654-3"],
                "contrato": contratos_dict["CT-2025-031"],
                "prioridad": prioridades_dict["Alta"],
                "estado": EstadoTicket.SUBSANADO_CONFORME,
                "descripcion": "Acumulación de escombros de podas bloqueando vereda oriente de Plaza de Armas.",
                "dias_atras": 7,
                "sector": "Plaza de Armas",
                "direccion": "Esquina Caupolicán con San Martín",
                "respuesta": "Retiro total de escombros ejecutado con camión tolva.",
                "conformidad": True,
            },
            {
                "codigo": "FIS-2026-0004",
                "numero": 4,
                "empresa": empresas_dict["79.567.890-1"],
                "area": areas_dict["Tránsito"],
                "supervisor": supervisores_dict["8.456.789-1"],
                "contrato": contratos_dict["CT-2026-001"],
                "prioridad": prioridades_dict["Muy alta"],
                "estado": EstadoTicket.CERRADO,
                "descripcion": "Pintura termoplástica de paso peatonal desprendida frente a Colegio San Vicente.",
                "dias_atras": 12,
                "sector": "Villa Alegre",
                "direccion": "Calle Prat 890",
                "respuesta": "Repintado completo con material termoplástico reflectante.",
                "conformidad": True,
                "cierre": True,
            },
            {
                "codigo": "FIS-2026-0005",
                "numero": 5,
                "empresa": empresas_dict["76.123.456-7"],
                "area": areas_dict["Obras Municipales"],
                "supervisor": supervisores_dict["9.876.543-2"],
                "contrato": contratos_dict["CT-2024-018"],
                "prioridad": prioridades_dict["Urgente"],
                "estado": EstadoTicket.VENCIDO,
                "descripcion": "Tapa de cámara de alcantarillado rota generando riesgo inminente de accidente.",
                "dias_atras": 6,
                "sector": "Población Lautaro",
                "direccion": "Pasaje Los Notros s/n",
            },
        ]

        for dt in demo_tickets:
            f_obs = hoy - timedelta(days=dt["dias_atras"])
            plazo = dt["prioridad"].dias_habiles
            f_venc = calcular_fecha_vencimiento(f_obs, plazo)

            ticket_obj, created = Ticket.objects.update_or_create(
                codigo=dt["codigo"],
                defaults={
                    "numero": dt["numero"],
                    "anio": 2026,
                    "empresa": dt["empresa"],
                    "area": dt["area"],
                    "supervisor": dt["supervisor"],
                    "contrato": dt["contrato"],
                    "prioridad": dt["prioridad"],
                    "creado_por": carolina_user,
                    "estado": dt["estado"],
                    "es_borrador": False,
                    "descripcion": dt["descripcion"],
                    "fecha_observacion": f_obs,
                    "plazo_dias_habiles": plazo,
                    "fecha_vencimiento": f_venc,
                    "sector": dt["sector"],
                    "direccion": dt["direccion"],
                    "referencia_ubicacion": "Inspección en terreno",
                    "latitud": -37.5028,
                    "longitud": -72.6739,
                    "fecha_subsanado": timezone.now() if dt.get("conformidad") else None,
                    "subsanado_por": carolina_user if dt.get("conformidad") else None,
                    "fecha_cierre": timezone.now() if dt.get("cierre") else None,
                    "cerrado_por": admin_user if dt.get("cierre") else None,
                    "comentario_cierre": "Cierre formal validado por ITO municipal." if dt.get("cierre") else None,
                },
            )

            # Participantes
            TicketParticipante.objects.get_or_create(
                ticket=ticket_obj,
                usuario=carolina_user,
                defaults={"rol": RolParticipante.CREADOR},
            )
            if dt["supervisor"].usuario:
                TicketParticipante.objects.get_or_create(
                    ticket=ticket_obj,
                    usuario=dt["supervisor"].usuario,
                    defaults={"rol": RolParticipante.SUPERVISOR},
                )

            # Actuación de creación
            TicketActuacion.objects.get_or_create(
                ticket=ticket_obj,
                tipo=TipoActuacion.CREACION,
                defaults={
                    "usuario": carolina_user,
                    "ciclo": 1,
                    "contenido": dt["descripcion"],
                    "estado_anterior": "",
                    "estado_nuevo": EstadoTicket.ABIERTO,
                },
            )

            # Actuación de respuesta si aplica
            if dt.get("respuesta"):
                TicketActuacion.objects.get_or_create(
                    ticket=ticket_obj,
                    tipo=TipoActuacion.RESPUESTA_EMPRESA,
                    defaults={
                        "usuario": dt["supervisor"].usuario,
                        "ciclo": 1,
                        "contenido": dt["respuesta"],
                        "estado_anterior": EstadoTicket.ABIERTO,
                        "estado_nuevo": EstadoTicket.RESPONDIDO,
                    },
                )

            # Actuación de conformidad si aplica
            if dt.get("conformidad"):
                TicketActuacion.objects.get_or_create(
                    ticket=ticket_obj,
                    tipo=TipoActuacion.CONFORMIDAD,
                    defaults={
                        "usuario": carolina_user,
                        "ciclo": 1,
                        "contenido": "Inspección en terreno verifica subsanación completa.",
                        "estado_anterior": EstadoTicket.RESPONDIDO,
                        "estado_nuevo": EstadoTicket.SUBSANADO_CONFORME,
                    },
                )

            # Actuación de cierre si aplica
            if dt.get("cierre"):
                TicketActuacion.objects.get_or_create(
                    ticket=ticket_obj,
                    tipo=TipoActuacion.CIERRE,
                    defaults={
                        "usuario": admin_user,
                        "ciclo": 1,
                        "contenido": "Cierre formal validado por ITO municipal.",
                        "estado_anterior": EstadoTicket.SUBSANADO_CONFORME,
                        "estado_nuevo": EstadoTicket.CERRADO,
                    },
                )

            self.stdout.write(f"  - Ticket '{ticket_obj.codigo}' ({ticket_obj.get_estado_display()}) listo.")

        self.stdout.write(self.style.SUCCESS("Datos iniciales poblados correctamente."))
