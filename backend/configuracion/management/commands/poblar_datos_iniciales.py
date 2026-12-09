import shutil
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from usuarios.models import RolUsuario, Usuario
from configuracion.models import Area, Prioridad, ParametroSistema
from contratos.models import (
    Empresa,
    Contrato,
    HistorialMontoContrato,
    OrdenCompra,
    Supervisor,
    EstadoOrdenCompra,
)
from tickets.models import (
    BorradorTicket,
    Ticket,
    TicketActuacion,
    TicketParticipante,
    EstadoTicket,
    TipoActuacion,
    RolParticipante,
)
from tickets.servicios import calcular_fecha_vencimiento


class Command(BaseCommand):
    help = "Reinicia los datos de prueba y deja 10 tickets con estados variados, conservando los usuarios existentes"

    def add_arguments(self, parser):
        parser.add_argument(
            "--noinput",
            action="store_true",
            help="No solicitar confirmación antes de borrar los datos actuales.",
        )

    def handle(self, *args, **options):
        if not options["noinput"]:
            respuesta = input(
                "Esto borrará tickets, borradores, empresas, contratos y notificaciones "
                "actuales, pero conservará los usuarios. ¿Continuar? [s/N]: "
            )
            if respuesta.lower() not in ("s", "si", "sí"):
                self.stdout.write(self.style.WARNING("Operación cancelada."))
                return

        self.stdout.write(self.style.NOTICE("Iniciando recarga de datos de prueba..."))

        with transaction.atomic():
            self._limpiar_datos()
            prioridades = self._crear_prioridades()
            areas = self._crear_areas()
            self._crear_parametros()

            usuarios = self._preparar_usuarios(areas)
            empresas, supervisores, contratos = self._crear_contratos(
                areas, usuarios["supervisores"], usuarios["admin"]
            )
            self._crear_tickets(
                hoy=timezone.localdate(),
                prioridades=prioridades,
                areas=areas,
                usuarios=usuarios,
                empresas=empresas,
                supervisores=supervisores,
                contratos=contratos,
            )

        self._limpiar_media()
        self.stdout.write(self.style.SUCCESS("Datos de prueba cargados: 10 tickets y usuarios conservados."))

    def _limpiar_datos(self):
        self.stdout.write("  - Eliminando tickets y borradores actuales...")
        Ticket.objects.all().delete()
        BorradorTicket.objects.all().delete()

        self.stdout.write("  - Eliminando contratos, empresas y supervisores...")
        OrdenCompra.objects.all().delete()
        Contrato.objects.all().delete()
        Supervisor.objects.all().delete()
        Empresa.objects.all().delete()

        self.stdout.write("  - Restableciendo catálogos y parámetros...")
        ParametroSistema.objects.all().delete()
        Prioridad.objects.all().delete()
        areas_en_uso = set(
            Usuario.objects.exclude(area_id__isnull=True).values_list("area_id", flat=True)
        ) | set(
            Usuario.areas.through.objects.values_list("area_id", flat=True)
        )
        Area.objects.exclude(pk__in=areas_en_uso).delete()

    def _crear_prioridades(self):
        prioridades_data = [
            {"nombre": "Urgente", "dias_habiles": 1, "orden": 1},
            {"nombre": "Muy alta", "dias_habiles": 2, "orden": 2},
            {"nombre": "Alta", "dias_habiles": 3, "orden": 3},
            {"nombre": "Normal", "dias_habiles": 5, "orden": 4},
            {"nombre": "Baja", "dias_habiles": 10, "orden": 5},
        ]
        prioridades = {}
        for prioridad in prioridades_data:
            obj = Prioridad.objects.create(**prioridad, activo=True)
            prioridades[obj.nombre] = obj
            self.stdout.write(f"  - Prioridad '{obj.nombre}' lista.")
        return prioridades

    def _crear_areas(self):
        areas_data = [
            {"nombre": "Obras Municipales", "descripcion": "Dirección de Obras y Construcción Urbana"},
            {"nombre": "SECPLAN", "descripcion": "Secretaría Comunal de Planificación"},
            {"nombre": "Aseo y Ornato", "descripcion": "Gestión de residuos, áreas verdes y limpieza"},
            {"nombre": "Medio Ambiente", "descripcion": "Fiscalización ambiental y ordenanzas"},
            {"nombre": "Tránsito", "descripcion": "Señalética y vialidad comunal"},
            {"nombre": "Finanzas", "descripcion": "Dirección de Administración y Finanzas"},
        ]
        areas = {}
        for area in areas_data:
            obj, _ = Area.objects.update_or_create(
                nombre=area["nombre"],
                defaults={"descripcion": area["descripcion"], "activo": True},
            )
            areas[obj.nombre] = obj
            self.stdout.write(f"  - Área '{obj.nombre}' lista.")
        return areas

    def _crear_parametros(self):
        parametros = [
            ("FRECUENCIA_RECORDATORIO_DIAS", "1", "Días entre avisos repetidos de vencimiento de tickets"),
            ("DIAS_ANTICIPACION_TICKET", "2", "Días hábiles de anticipación para avisar el vencimiento de tickets"),
            ("REPETIR_AVISOS_TICKET", "True", "Repite los avisos de vencimiento de tickets"),
            ("HORA_CORTE_DIAS_HABILES", "17:30", "Hora oficial de corte para cómputo de días hábiles"),
            ("DIAS_ANTICIPACION_CONTRATO", "30", "Días de anticipación para avisar el vencimiento de contratos"),
            ("REPETIR_AVISOS_CONTRATO", "False", "Repite los avisos de vencimiento de contratos"),
            ("FRECUENCIA_AVISOS_CONTRATO_DIAS", "5", "Días entre avisos repetidos de vencimiento de contratos"),
            ("MINUTOS_EDICION_TICKET", "30", "Minutos que el creador puede editar un ticket (1 a 30)"),
        ]
        for clave, valor, descripcion in parametros:
            ParametroSistema.objects.create(clave=clave, valor=valor, descripcion=descripcion)

    def _usuario_existente(self, email):
        return Usuario.objects.filter(email__iexact=email).first()

    def _crear_usuario_si_falta(self, email, password, **defaults):
        usuario = self._usuario_existente(email)
        if usuario:
            return usuario
        return Usuario.objects.create_user(email=email, password=password, **defaults)

    def _preparar_usuarios(self, areas):
        admin = self._crear_usuario_si_falta(
            "admin@nacimiento.cl",
            "admin1234",
            nombre="Administrador General",
            rut="11.111.111-1",
            rol=RolUsuario.ADMINISTRADOR,
            puede_dar_conformidad=True,
            puede_reabrir=True,
            is_staff=True,
            is_superuser=True,
        )
        director = self._crear_usuario_si_falta(
            "director.obras@nacimiento.cl",
            "director1234",
            nombre="Director Obras",
            rut="22.222.222-2",
            rol=RolUsuario.DIRECTOR,
            puede_dar_conformidad=True,
            puede_reabrir=True,
            is_staff=True,
            area=areas["Obras Municipales"],
        )
        carolina = self._crear_usuario_si_falta(
            "carolina.vega@nacimiento.cl",
            "carolina1234",
            nombre="Carolina Vega",
            rut="12.345.678-9",
            rol=RolUsuario.USUARIO_MUNICIPAL,
            puede_dar_conformidad=True,
            puede_reabrir=False,
            is_staff=True,
            area=areas["Obras Municipales"],
        )
        jorge = self._crear_usuario_si_falta(
            "jorge.paredes@nacimiento.cl",
            "jorge1234",
            nombre="Jorge Paredes",
            rut="13.456.789-0",
            rol=RolUsuario.USUARIO_MUNICIPAL,
            puede_dar_conformidad=False,
            puede_reabrir=False,
            is_staff=True,
            area=areas["Obras Municipales"],
        )

        municipales = (carolina, jorge, director, admin)
        creador = next(
            (u for u in municipales if u.is_active and u.rol != RolUsuario.SUPERVISOR_EMPRESA),
            None,
        )
        if creador is None:
            creador = Usuario.objects.filter(
                is_active=True,
                rol__in=(RolUsuario.ADMINISTRADOR, RolUsuario.DIRECTOR, RolUsuario.USUARIO_MUNICIPAL),
            ).order_by("pk").first()
        if creador is None:
            creador = Usuario.objects.create_user(
                email="demo.municipal@nacimiento.cl",
                password="demo1234",
                nombre="Usuario Municipal Demo",
                rol=RolUsuario.USUARIO_MUNICIPAL,
                area=areas["Obras Municipales"],
            )

        cerrador = next(u for u in (admin, director, creador) if u.is_active)
        return {
            "admin": admin,
            "director": director,
            "creador": creador,
            "cerrador": cerrador,
            "supervisores": {
                "76.123.456-7": self._preparar_supervisor(
                    "losandes@nacimiento.cl",
                    "Patricia Muñoz",
                ),
                "78.456.789-0": self._preparar_supervisor(
                    "pavimentos@nacimiento.cl",
                    "Carlos Herrera",
                ),
                "77.890.123-4": self._preparar_supervisor(
                    "verdesur@nacimiento.cl",
                    "Andrea Rojas",
                ),
                "79.567.890-1": self._preparar_supervisor(
                    "mvcentro@nacimiento.cl",
                    "Felipe Contreras",
                ),
            },
        }

    def _preparar_supervisor(self, email, nombre):
        usuario = self._usuario_existente(email)
        if usuario is None:
            usuario = self._crear_usuario_si_falta(
                email,
                "demo1234",
                nombre=nombre,
                rut=None,
                rol=RolUsuario.SUPERVISOR_EMPRESA,
                puede_dar_conformidad=False,
                puede_reabrir=False,
            )
        elif usuario.rol != RolUsuario.SUPERVISOR_EMPRESA or not usuario.is_active:
            email_respaldo = f"demo.{email.split('@')[0]}@nacimiento.cl"
            usuario = self._crear_usuario_si_falta(
                email_respaldo,
                "demo1234",
                nombre=nombre,
                rut=None,
                rol=RolUsuario.SUPERVISOR_EMPRESA,
                puede_dar_conformidad=False,
                puede_reabrir=False,
            )
        return usuario

    def _crear_contratos(self, areas, usuarios_supervisores, usuario_admin=None):
        empresas_info = [
            {
                "rut": "76.123.456-7",
                "nombre": "Constructora Los Andes SpA",
                "email_contacto": "contacto@losandes.cl",
                "direccion_comercial": "Av. Bernardo O'Higgins 1240, Nacimiento",
                "direccion_base": "Oficina de obra, Camino a San Ramón Km 3, Nacimiento",
                "contacto_administrador_nombre": "Rodrigo Salazar",
                "contacto_administrador_correo": "rodrigo.salazar@losandes.cl",
                "contacto_administrador_telefono": "+56 9 4412 8731",
                "contacto_supervisor_nombre": "Patricia Muñoz",
                "contacto_supervisor_correo": "losandes@nacimiento.cl",
                "contacto_supervisor_telefono": "+56 9 5518 2204",
            },
            {
                "rut": "77.890.123-4",
                "nombre": "Servicios Integrales Verde Sur SpA",
                "email_contacto": "contacto@verdesur.cl",
                "direccion_comercial": "Camino a Las Viñas 87, Nacimiento",
                "direccion_base": "Base de operaciones, Sector El Arenal, Nacimiento",
                "contacto_administrador_nombre": "Camila Fuentes",
                "contacto_administrador_correo": "camila.fuentes@verdesur.cl",
                "contacto_administrador_telefono": "+56 9 4321 7788",
                "contacto_supervisor_nombre": "Andrea Rojas",
                "contacto_supervisor_correo": "verdesur@nacimiento.cl",
                "contacto_supervisor_telefono": "+56 9 6120 4471",
            },
            {
                "rut": "78.456.789-0",
                "nombre": "Pavimentos Urbanos Ltda.",
                "email_contacto": "contacto@pavimentosurbanos.cl",
                "direccion_comercial": "Av. Los Carrera 2190, Nacimiento",
                "direccion_base": "Planta de áridos, Ruta 156 Km 4, Nacimiento",
                "contacto_administrador_nombre": "Marcelo Torres",
                "contacto_administrador_correo": "marcelo.torres@pavimentosurbanos.cl",
                "contacto_administrador_telefono": "+56 9 3874 1150",
                "contacto_supervisor_nombre": "Carlos Herrera",
                "contacto_supervisor_correo": "pavimentos@nacimiento.cl",
                "contacto_supervisor_telefono": "+56 9 7240 6632",
            },
            {
                "rut": "79.567.890-1",
                "nombre": "Mantención Vial del Centro Ltda.",
                "email_contacto": "contacto@mvcentro.cl",
                "direccion_comercial": "Calle San Martín 455, Nacimiento",
                "direccion_base": "Base de mantención, Sector Estación, Nacimiento",
                "contacto_administrador_nombre": "Daniela Soto",
                "contacto_administrador_correo": "daniela.soto@mvcentro.cl",
                "contacto_administrador_telefono": "+56 9 5093 8826",
                "contacto_supervisor_nombre": "Felipe Contreras",
                "contacto_supervisor_correo": "mvcentro@nacimiento.cl",
                "contacto_supervisor_telefono": "+56 9 6645 3017",
            },
        ]
        empresas = {}
        for info in empresas_info:
            empresas[info["rut"]] = Empresa.objects.create(activo=True, **info)

        supervisores = {
            rut: Supervisor.objects.create(
                usuario=usuario,
                empresa=empresas[rut],
                area=areas["Obras Municipales"],
                telefono="+56911223344",
                activo=True,
            )
            for rut, usuario in usuarios_supervisores.items()
        }

        hoy = timezone.localdate()
        contratos_data = [
            {
                "codigo": "CT-2024-018",
                "nombre": "Mantención de Vías Urbanas y Veredas",
                "empresa_rut": "76.123.456-7",
                "dias": 5,
                "id_licitacion": "1050-12-LR24",
                "monto_actual": 45800000,
                "monto_anterior": 43100000,
                "motivo": "Reajuste IPC 2026",
            },
            {
                "codigo": "CT-2025-027",
                "nombre": "Repavimentación Sector Central",
                "empresa_rut": "78.456.789-0",
                "dias": 3,
                "id_licitacion": "2380-45-LP25",
                "monto_actual": 28450000,
                "monto_anterior": 27200000,
                "motivo": "Reajuste IPC 2026",
            },
            {
                "codigo": "CT-2025-031",
                "nombre": "Conservación de Áreas Verdes y Ornato",
                "empresa_rut": "77.890.123-4",
                "dias": 5,
                "id_licitacion": "3120-18-LR25",
                "monto_actual": 19750000,
                "monto_anterior": 18900000,
                "motivo": "Modificación de contrato por mayor superficie",
            },
            {
                "codigo": "CT-2026-001",
                "nombre": "Demarcación y Señalética Comunal",
                "empresa_rut": "79.567.890-1",
                "dias": 2,
                "id_licitacion": "4015-22-LP26",
                "monto_actual": 12300000,
                "monto_anterior": 11800000,
                "motivo": "Reajuste IPC 2026",
            },
        ]
        contratos = {}
        for datos in contratos_data:
            contrato = Contrato.objects.create(
                codigo=datos["codigo"],
                id_licitacion=datos["id_licitacion"],
                nombre=datos["nombre"],
                empresa=empresas[datos["empresa_rut"]],
                fecha_inicio=hoy - timedelta(days=180),
                fecha_termino=hoy + timedelta(days=180),
                monto_actual=datos["monto_actual"],
                dias_respuesta_ticket=datos["dias"],
                activo=True,
            )
            OrdenCompra.objects.create(
                contrato=contrato,
                codigo=f"OC-{datos['codigo'][3:]}-01",
                monto=18500000,
                fecha=hoy - timedelta(days=90),
                estado=EstadoOrdenCompra.EMITIDA,
            )
            HistorialMontoContrato.objects.create(
                contrato=contrato,
                monto_anterior=datos["monto_anterior"],
                monto_nuevo=datos["monto_actual"],
                motivo=datos["motivo"],
                usuario=usuario_admin,
            )
            contratos[datos["codigo"]] = contrato
        return empresas, supervisores, contratos

    def _crear_tickets(self, hoy, prioridades, areas, usuarios, empresas, supervisores, contratos):
        demo_tickets = [
            {
                "numero": 1,
                "empresa": "76.123.456-7",
                "area": "Obras Municipales",
                "contrato": "CT-2024-018",
                "prioridad": "Normal",
                "estado": EstadoTicket.ABIERTO,
                "descripcion": "Grieta de 3 metros en pavimento recién hormigonado en calle Los Copihues.",
                "dias_atras": 1,
                "sector": "Villa Maitenrehue",
                "direccion": "Calle Los Copihues 450",
                "latitud": -37.4989049,
                "longitud": -72.6811857,
            },
            {
                "numero": 2,
                "empresa": "77.890.123-4",
                "area": "Aseo y Ornato",
                "contrato": "CT-2025-031",
                "prioridad": "Alta",
                "estado": EstadoTicket.ABIERTO,
                "descripcion": "Acumulación de escombros de podas bloqueando la vereda oriente de la Plaza de Armas.",
                "dias_atras": 0,
                "sector": "Centro",
                "direccion": "Plaza de Armas, Nacimiento",
                "latitud": -37.5019349,
                "longitud": -72.6730370,
                "comentario": "Se solicita a la empresa informar la fecha estimada de retiro.",
            },
            {
                "numero": 3,
                "empresa": "78.456.789-0",
                "area": "Obras Municipales",
                "contrato": "CT-2025-027",
                "prioridad": "Normal",
                "estado": EstadoTicket.RESPONDIDO,
                "descripcion": "Falta señalización y barreras de contención en excavación profunda.",
                "dias_atras": 2,
                "sector": "Población Entre Ríos",
                "direccion": "Avenida Estación 484",
                "latitud": -37.5042383,
                "longitud": -72.6622344,
                "respuesta": "Se instalaron 6 balizas destellantes y vallas metálicas reglamentarias según registro adjunto.",
            },
            {
                "numero": 4,
                "empresa": "79.567.890-1",
                "area": "Tránsito",
                "contrato": "CT-2026-001",
                "prioridad": "Muy alta",
                "estado": EstadoTicket.RESPONDIDO,
                "descripcion": "Pintura termoplástica de paso peatonal desprendida frente a la Escuela El Saber.",
                "dias_atras": 0,
                "sector": "Villa Alegre",
                "direccion": "Calle San Martín 480",
                "latitud": -37.5016495,
                "longitud": -72.6719079,
                "respuesta": "Repintado completo con material termoplástico reflectante.",
                "comentario": "La respuesta queda pendiente de revisión municipal.",
            },
            {
                "numero": 5,
                "empresa": "77.890.123-4",
                "area": "Aseo y Ornato",
                "contrato": "CT-2025-031",
                "prioridad": "Alta",
                "estado": EstadoTicket.REQUIERE_NUEVA_SUBSANACION,
                "descripcion": "Riego insuficiente en paños de césped recién instalados en el Parque Río Vergara.",
                "dias_atras": 1,
                "sector": "Parque Río Vergara",
                "direccion": "Sendero Parque Río Vergara",
                "latitud": -37.5112729,
                "longitud": -72.6655436,
                "respuesta": "Se reprogramó el calendario de riego del sector sur y se repondrán las especies perdidas.",
                "solicitud": "Falta acreditar la reposición de las especies perdidas. Se solicita nuevo antecedente fotográfico.",
            },
            {
                "numero": 6,
                "empresa": "78.456.789-0",
                "area": "Obras Municipales",
                "contrato": "CT-2025-027",
                "prioridad": "Baja",
                "estado": EstadoTicket.REQUIERE_NUEVA_SUBSANACION,
                "descripcion": "Soleras dañadas y demarcación vial desgastada en el cruce peatonal de Avenida General Prieto.",
                "dias_atras": 2,
                "sector": "Villa Los Castaños",
                "direccion": "Avenida General Prieto 880",
                "latitud": -37.5068687,
                "longitud": -72.6713317,
                "respuesta": "Se ejecutó la reposición de soleras y la restauración de la demarcación vial.",
                "solicitud": "La demarcación no cubre el ancho completo del cruce. Se solicita completar la faena.",
                "comentario": "Se recuerda que el nuevo ciclo requiere una nueva respuesta de la empresa.",
            },
            {
                "numero": 7,
                "empresa": "76.123.456-7",
                "area": "Obras Municipales",
                "contrato": "CT-2024-018",
                "prioridad": "Urgente",
                "estado": EstadoTicket.VENCIDO,
                "descripcion": "Tapa de cámara de alcantarillado rota generando riesgo inminente de accidente.",
                "dias_atras": 20,
                "sector": "Población El Pinar",
                "direccion": "Pasaje Los Notros s/n",
                "latitud": -37.4988057,
                "longitud": -72.6813346,
            },
            {
                "numero": 8,
                "empresa": "77.890.123-4",
                "area": "Medio Ambiente",
                "contrato": "CT-2025-031",
                "prioridad": "Normal",
                "estado": EstadoTicket.SUBSANADO_CONFORME,
                "descripcion": "Árboles podados sin retiro oportuno de residuos vegetales en el perímetro de la Plaza Los Castaños.",
                "dias_atras": 8,
                "sector": "Villa Los Castaños",
                "direccion": "Plaza Los Castaños",
                "latitud": -37.4984578,
                "longitud": -72.6826973,
                "respuesta": "Se retiró la totalidad de los residuos vegetales. Se adjunta registro fotográfico de la faena.",
                "conformidad": "Verificado en terreno: residuos retirados y sector despejado.",
            },
            {
                "numero": 9,
                "empresa": "78.456.789-0",
                "area": "Tránsito",
                "contrato": "CT-2025-027",
                "prioridad": "Alta",
                "estado": EstadoTicket.CERRADO,
                "descripcion": "Señalética provisoria de corte de calzada retirada antes del término de la faena.",
                "dias_atras": 15,
                "sector": "Población O'Higgins",
                "direccion": "Avenida Julio Hemmelmann 1115",
                "latitud": -37.5004808,
                "longitud": -72.6866914,
                "respuesta": "Se repuso la señalética y se reforzó la delimitación del área de trabajo.",
                "conformidad": "Se verificó la señalética instalada conforme a la especificación técnica.",
                "cierre": "Cierre formal validado por ITO municipal.",
            },
            {
                "numero": 10,
                "empresa": "76.123.456-7",
                "area": "Obras Municipales",
                "contrato": "CT-2024-018",
                "prioridad": "Normal",
                "estado": EstadoTicket.CERRADO,
                "descripcion": "Baches sin reparar en acceso a paso peatonal regulado; reparación incompleta.",
                "dias_atras": 25,
                "sector": "Villa Maitenrehue",
                "direccion": "Calle Los Copihues 120",
                "latitud": -37.4994595,
                "longitud": -72.6805868,
                "respuesta": "Se ejecutó el bacheo del tramo superior.",
                "solicitud": "La reparación no cubre todo el ancho del paso peatonal. Se solicita completar la faena.",
                "respuesta2": "Se completó la reparación del ancho total del paso peatonal y se compactó el sector.",
                "conformidad": "Inspección final en terreno conforme a la especificación técnica.",
                "cierre": "Ticket cerrado con conformidad técnica.",
            },
        ]

        for datos in demo_tickets:
            empresa = empresas[datos["empresa"]]
            supervisor = supervisores[datos["empresa"]]
            prioridad = prioridades[datos["prioridad"]]
            fecha_observacion = hoy - timedelta(days=datos["dias_atras"])
            fecha_vencimiento = calcular_fecha_vencimiento(fecha_observacion, prioridad.dias_habiles)
            ahora = timezone.now()
            # Se dejan horas de margen para que ningún evento quede en el futuro.
            fecha_creacion = ahora - timedelta(days=datos["dias_atras"], hours=6)
            fecha_subsanado = None
            fecha_cierre = None

            ticket = Ticket.objects.create(
                codigo=f"FIS-{hoy.year}-{datos['numero']:04d}",
                numero=datos["numero"],
                anio=hoy.year,
                empresa=empresa,
                area=areas[datos["area"]],
                supervisor=supervisor,
                contrato=contratos[datos["contrato"]],
                prioridad=prioridad,
                creado_por=usuarios["creador"],
                estado=datos["estado"],
                es_borrador=False,
                descripcion=datos["descripcion"],
                fecha_observacion=fecha_observacion,
                plazo_dias_habiles=prioridad.dias_habiles,
                fecha_vencimiento=fecha_vencimiento,
                sector=datos["sector"],
                direccion=datos["direccion"],
                referencia_ubicacion="Inspección en terreno",
                latitud=datos["latitud"],
                longitud=datos["longitud"],
                fecha_subsanado=fecha_subsanado,
                subsanado_por=usuarios["creador"] if datos.get("conformidad") else None,
                fecha_cierre=fecha_cierre,
                cerrado_por=usuarios["cerrador"] if datos.get("cierre") else None,
                comentario_cierre=datos.get("cierre"),
            )
            Ticket.objects.filter(pk=ticket.pk).update(fecha_creacion=fecha_creacion)

            TicketParticipante.objects.create(
                ticket=ticket,
                usuario=usuarios["creador"],
                rol=RolParticipante.CREADOR,
            )
            if supervisor.usuario_id != usuarios["creador"].pk:
                TicketParticipante.objects.create(
                    ticket=ticket,
                    usuario=supervisor.usuario,
                    rol=RolParticipante.SUPERVISOR,
                )

            eventos = [
                (TipoActuacion.CREACION, usuarios["creador"], datos["descripcion"], "", EstadoTicket.ABIERTO, 1),
            ]
            if datos.get("respuesta"):
                eventos.append((
                    TipoActuacion.RESPUESTA_EMPRESA,
                    supervisor.usuario,
                    datos["respuesta"],
                    EstadoTicket.ABIERTO,
                    EstadoTicket.RESPONDIDO,
                    1,
                ))
            if datos.get("solicitud"):
                eventos.append((
                    TipoActuacion.SOLICITUD_SUBSANACION,
                    usuarios["creador"],
                    datos["solicitud"],
                    EstadoTicket.RESPONDIDO,
                    EstadoTicket.REQUIERE_NUEVA_SUBSANACION,
                    2,
                ))
            if datos.get("respuesta2"):
                eventos.append((
                    TipoActuacion.RESPUESTA_EMPRESA,
                    supervisor.usuario,
                    datos["respuesta2"],
                    EstadoTicket.REQUIERE_NUEVA_SUBSANACION,
                    EstadoTicket.RESPONDIDO,
                    2,
                ))
            if datos.get("comentario"):
                eventos.append((
                    TipoActuacion.COMENTARIO,
                    usuarios["creador"],
                    datos["comentario"],
                    "",
                    "",
                    2 if datos.get("solicitud") else 1,
                ))
            if datos.get("conformidad"):
                eventos.append((
                    TipoActuacion.CONFORMIDAD,
                    usuarios["creador"],
                    datos["conformidad"],
                    EstadoTicket.RESPONDIDO,
                    EstadoTicket.SUBSANADO_CONFORME,
                    2 if datos.get("solicitud") else 1,
                ))
            if datos.get("cierre"):
                eventos.append((
                    TipoActuacion.CIERRE,
                    usuarios["cerrador"],
                    datos["cierre"],
                    EstadoTicket.SUBSANADO_CONFORME,
                    EstadoTicket.CERRADO,
                    2 if datos.get("solicitud") else 1,
                ))
            if datos["estado"] == EstadoTicket.VENCIDO:
                eventos.append((
                    TipoActuacion.VENCIMIENTO,
                    None,
                    f"Plazo de respuesta ({prioridad.dias_habiles} días hábiles) expirado el {fecha_vencimiento.strftime('%d-%m-%Y')}.",
                    EstadoTicket.ABIERTO,
                    EstadoTicket.VENCIDO,
                    1,
                ))

            for indice, (tipo, usuario, contenido, estado_anterior, estado_nuevo, ciclo) in enumerate(eventos):
                actuacion = TicketActuacion.objects.create(
                    ticket=ticket,
                    usuario=usuario,
                    tipo=tipo,
                    ciclo=ciclo,
                    contenido=contenido,
                    estado_anterior=estado_anterior,
                    estado_nuevo=estado_nuevo,
                )
                TicketActuacion.objects.filter(pk=actuacion.pk).update(
                    created_at=fecha_creacion + timedelta(hours=indice + 1)
                )

            fecha_subsanado = next(
                (
                    fecha_creacion + timedelta(hours=indice + 1)
                    for indice, evento in enumerate(eventos)
                    if evento[0] == TipoActuacion.CONFORMIDAD
                ),
                None,
            )
            fecha_cierre = next(
                (
                    fecha_creacion + timedelta(hours=indice + 1)
                    for indice, evento in enumerate(eventos)
                    if evento[0] == TipoActuacion.CIERRE
                ),
                None,
            )
            Ticket.objects.filter(pk=ticket.pk).update(
                fecha_subsanado=fecha_subsanado,
                fecha_cierre=fecha_cierre,
            )

            self.stdout.write(f"  - Ticket '{ticket.codigo}' ({ticket.get_estado_display()}) listo.")

    def _limpiar_media(self):
        media_root = Path(settings.MEDIA_ROOT)
        for subdir in ("adjuntos_tickets", "borradores"):
            path = media_root / subdir
            if path.exists():
                shutil.rmtree(path)
                self.stdout.write(f"  - Eliminado {path}")
