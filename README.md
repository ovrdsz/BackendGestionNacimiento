# Backend - Plataforma de Gestión de Tickets de Fiscalización de Contratos
## Ilustre Municipalidad de Nacimiento

API REST y panel administrativo desarrollado en Django, Django REST Framework y PostgreSQL, empaquetado en contenedores Docker para su despliegue on-premise en los servidores municipales.

---

## Requisitos Previos

- Docker y Docker Compose instalados.

---

## Inicio del Proyecto con Docker

### 1. Variables de Entorno
Copiar el archivo de variables de ejemplo si no existe el archivo `.env`:

```bash
cp .env.example .env
```

Configurar los valores de base de datos y puertos:
```env
POSTGRES_DB=gestion_tickets
POSTGRES_USER=gestion_tickets
POSTGRES_PASSWORD=una-clave-segura
POSTGRES_HOST=db
POSTGRES_PORT=5432
DJANGO_PORT=8000
DEBUG=1
```

### 2. Construir y Levantar los Contenedores
Construir las imágenes e iniciar la base de datos y la API:

```bash
docker compose up --build
```

### 3. Cargar Datos Semilla y Usuarios Iniciales
Con los contenedores en ejecución, ejecutar en otra terminal:

```bash
docker compose exec web python manage.py poblar_datos_iniciales
```

Este comando carga las prioridades oficiales, áreas municipales, parámetros del sistema y usuarios de prueba.

---

### 4. Ejecutar Pruebas Automatizadas
Ejecutar la suite completa de pruebas unitarias y de integración:

```bash
docker compose exec web python manage.py test
```

### 5. Tareas Programadas y Verificación de Vencimientos
Ejecutar la verificación periódica de plazos legales vencidos y la emisión de recordatorios automáticos:

```bash
docker compose exec web python manage.py revisar_vencimientos
docker compose exec web python manage.py emitir_recordatorios
```

---

## Documentación Interactiva de la API (Swagger / OpenAPI 3)

El backend cuenta con documentación OpenAPI 3 generada automáticamente mediante `drf-spectacular`:

- Swagger UI Interactivo: http://localhost:8000/api/docs/
- Documentación ReDoc: http://localhost:8000/api/redoc/
- Esquema OpenAPI (JSON / YAML): http://localhost:8000/api/schema/

---

## Cuentas y Credenciales de Prueba

El comando `poblar_datos_iniciales` registra las siguientes credenciales:

| Rol | Correo / Usuario | Contraseña | Acceso / Propósito |
| :--- | :--- | :--- | :--- |
| Administrador | admin@nacimiento.cl | admin1234 | Panel administrativo `/admin/` y gestión total |
| Director Municipal | director.obras@nacimiento.cl | director1234 | Visar conformidad técnica y cerrar tickets |
| Inspectora Municipal | carolina.vega@nacimiento.cl | carolina1234 | Crear observaciones y visar conformidad |
| Supervisor Contratista | patricia.munoz@losandes.cl | supervisor1234 | Terreno, responder y adjuntar evidencias |
| Supervisor Contratista | carlos.herrera@pavimentosurbanos.cl | supervisor1234 | Terreno, responder y adjuntar evidencias |

- Panel de Administración Django: http://localhost:8000/admin/
- API Base: http://localhost:8000/api/

---
