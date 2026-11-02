# Backend - Plataforma de Gestión de Tickets de Fiscalización de Contratos
## Ilustre Municipalidad de Nacimiento

API REST y panel administrativo desarrollado en **Django 6**, **Django REST Framework** y **PostgreSQL 16**, empaquetado en contenedores Docker para su despliegue y conexión directa con el Frontend Next.js.

---

## Requisitos Previos

- Docker y Docker Compose instalados.

---

## Inicio Rápido con Docker

### 1. Variables de Entorno
Copiar el archivo de variables de ejemplo si no existe el archivo `.env`:

```bash
cp .env.example .env
```

Configurar los valores de base de datos y puertos según corresponda:
```env
POSTGRES_DB=gestion_tickets
POSTGRES_USER=gestion_tickets
POSTGRES_PASSWORD=replace-with-a-strong-password
POSTGRES_HOST=db
POSTGRES_PORT=5432
DJANGO_PORT=8000
DEBUG=1
```

### 2. Construir y Levantar los Contenedores
```bash
docker compose up -d --build
```
*(Al iniciar, el contenedor crea automáticamente la red Docker compartida `red-muni`, asigna el nombre `muni-backend` y aplica las migraciones de base de datos).*

### 3. Cargar Datos Iniciales y Usuarios de Prueba
Con los contenedores en ejecución, ejecutar:

```bash
docker compose exec web python manage.py poblar_datos_iniciales
```

Este comando carga:
- Prioridades oficiales (Urgente, Muy Alta, Alta, Normal, Baja).
- Áreas municipales de fiscalización.
- Feriados legales vigentes en Chile.
- Parámetros de sistema.
- Empresas y contratos de prueba.
- Cuentas de usuario de prueba (detalladas abajo).

---

## Conexión con el Frontend (Next.js)

El backend y el frontend se comunican de forma nativa a través de la red Docker compartida `red-muni`.

- **Nombre de contenedor del backend:** `muni-backend`
- **Puerto interno:** `8000`
- **URL para el Frontend en Docker:** `http://muni-backend:8000`
- **URL para el Frontend en desarrollo local (`npm run dev`):** `http://127.0.0.1:8000`

---

## Cuentas y Credenciales de Prueba

El comando `poblar_datos_iniciales` registra las siguientes credenciales para acceder desde el Frontend o el Django Admin:

| Rol | Correo / Usuario | Contraseña | Acceso / Propósito |
| :--- | :--- | :--- | :--- |
| **Administrador** | `admin@nacimiento.cl` | `admin1234` | Panel administrativo `/admin/`, módulo admin y gestión total |
| **Director Municipal** | `director.obras@nacimiento.cl` | `director1234` | Visar conformidad técnica, cerrar tickets y generar enlaces |
| **Inspectora Municipal** | `carolina.vega@nacimiento.cl` | `carolina1234` | Crear observaciones y visar conformidad |
| **Inspector Municipal** | `jorge.paredes@nacimiento.cl` | `jorge1234` | Crear observaciones de fiscalización en terreno |
| **Supervisor Contratista** | `patricia.munoz@losandes.cl` | `supervisor1234` | Constructora Los Andes: responder observaciones y adjuntar evidencias |
| **Supervisor Contratista** | `carlos.herrera@pavimentosurbanos.cl` | `supervisor1234` | Pavimentos Urbanos |

---

## Documentación Interactiva de la API (Swagger / OpenAPI 3)

El backend cuenta con documentación OpenAPI 3 generada automáticamente mediante `drf-spectacular`:

- **Swagger UI Interactivo:** [http://localhost:8000/api/docs/](http://localhost:8000/api/docs/)
- **Documentación ReDoc:** [http://localhost:8000/api/redoc/](http://localhost:8000/api/redoc/)
- **Esquema OpenAPI (JSON):** [http://localhost:8000/api/schema/](http://localhost:8000/api/schema/)
- **Panel de Administración Django:** [http://localhost:8000/admin/](http://localhost:8000/admin/)

---

## Pruebas y Tareas Programadas

```bash
# Ejecutar suite de pruebas unitarias y de integración
docker compose exec web python manage.py test

# Verificación de vencimientos y recordatorios (manualmente)
docker compose exec web python manage.py revisar_vencimientos
docker compose exec web python manage.py emitir_recordatorios
```
