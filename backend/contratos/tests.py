from datetime import date, timedelta

from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from usuarios.models import RolUsuario, Usuario

from .models import Contrato, Empresa


class ContratoAPITestCase(APITestCase):
    def setUp(self):
        self.usuario = Usuario.objects.create_user(
            email="admin@test.cl",
            password="pass",
            nombre="Admin",
            rut="11.111.111-1",
            rol=RolUsuario.ADMINISTRADOR,
        )
        self.empresa = Empresa.objects.create(
            rut="76.123.456-7",
            nombre="Constructora Los Andes SpA",
        )
        self.client.force_authenticate(user=self.usuario)

    def test_listado_usa_campos_planos_de_empresa(self):
        Contrato.objects.create(
            codigo="CT-2026-001",
            nombre="Mantención de vías",
            empresa=self.empresa,
            fecha_inicio=date(2026, 1, 1),
            fecha_termino=date(2026, 12, 31),
            dias_respuesta_ticket=5,
        )

        response = self.client.get("/api/contratos/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        contrato = response.data[0]
        self.assertEqual(contrato["empresa_rut"], self.empresa.rut)
        self.assertEqual(contrato["empresa_nombre"], self.empresa.nombre)
        self.assertEqual(contrato["dias_respuesta_ticket"], 5)

    def test_vigencia_considera_fechas_y_estado_activo(self):
        hoy = timezone.localdate()
        casos = [
            ("CT-VIGENTE", hoy - timedelta(days=1), hoy + timedelta(days=1), True, True),
            ("CT-INICIA-HOY", hoy, hoy + timedelta(days=1), True, True),
            ("CT-TERMINA-HOY", hoy - timedelta(days=1), hoy, True, True),
            ("CT-FUTURO", hoy + timedelta(days=1), hoy + timedelta(days=30), True, False),
            ("CT-VENCIDO", hoy - timedelta(days=30), hoy - timedelta(days=1), True, False),
            ("CT-INACTIVO", hoy - timedelta(days=1), hoy + timedelta(days=1), False, False),
        ]
        for codigo, inicio, termino, activo, _ in casos:
            Contrato.objects.create(
                codigo=codigo,
                nombre=codigo,
                empresa=self.empresa,
                fecha_inicio=inicio,
                fecha_termino=termino,
                dias_respuesta_ticket=5,
                activo=activo,
            )

        response = self.client.get("/api/contratos/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        vigencia = {contrato["codigo"]: contrato["vigente"] for contrato in response.data}
        self.assertEqual(
            vigencia,
            {codigo: esperado for codigo, _, _, _, esperado in casos},
        )

    def test_crear_contrato_con_empresa_rut(self):
        response = self.client.post(
            "/api/contratos/",
            {
                "codigo": "CT-2026-002",
                "nombre": "Mejoramiento de veredas",
                "empresa_rut": self.empresa.rut,
                "fecha_inicio": "2026-02-01",
                "fecha_termino": "2026-11-30",
                "dias_respuesta_ticket": 7,
            },
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        contrato = Contrato.objects.get(codigo="CT-2026-002")
        self.assertEqual(contrato.empresa, self.empresa)
        self.assertEqual(contrato.dias_respuesta_ticket, 7)
