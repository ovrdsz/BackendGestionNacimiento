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
SECRET_KEY=replace-with-a-long-random-value
ALLOWED_HOSTS=localhost,127.0.0.1
CORS_ALLOWED_ORIGINS=http://localhost:3000
FRONTEND_URL=http://localhost:3000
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

Para entornos desechables se puede omitir la confirmación con `--noinput`.

Este comando reinicia los datos de prueba: elimina tickets, borradores, empresas,
contratos, órdenes, notificaciones, prioridades y parámetros actuales, y vuelve a crear:
- Prioridades oficiales (Urgente, Muy Alta, Alta, Normal, Baja).
- Áreas municipales de fiscalización, conservando las asignadas a usuarios existentes.
- Parámetros de sistema.
- Empresas, contratos y órdenes de compra de prueba.
- 10 tickets con estados variados e historial en la bitácora.
- Cuentas de usuario de prueba solo si no existen; las cuentas existentes conservan
  sus contraseñas, roles y áreas.

No lo ejecutes contra datos reales.

---

## Respaldos locales

El servicio `backup` guarda cada día a las 02:00 (zona `America/Santiago`) una
copia de PostgreSQL y de los archivos de `/media` en el volumen `respaldos_data`.
Conserva los últimos 7 días por defecto; se puede cambiar con
`RESPALDO_RETENCION_DIAS` en `.env`. La ejecución la programa Ofelia, igual que
las tareas de vencimientos y correos. Si Ofelia ya estaba corriendo, reinicia
`cron` una vez para que registre el nuevo trabajo.

Para generar y revisar una copia inmediata:

```bash
docker compose exec backup sh /usr/local/bin/respaldo.sh
docker compose exec backup ls -lh /respaldos
```

Para verificar una copia antes de restaurar:

```bash
docker compose exec backup sh -c 'pg_restore --list /respaldos/base-*.dump | head'
docker compose exec backup sh -c 'tar -tzf /respaldos/media-*.tar.gz | head'
```

La restauración debe hacerse en una mantención controlada, con el frontend
detenido. Los respaldos quedan en el mismo servidor, por lo que protegen ante
errores de la aplicación pero no ante la pérdida del host o del disco. En
producción conviene copiarlos también fuera del servidor y restringir el acceso
al volumen, porque contienen datos personales y fotografías.

---

## Conexión con el Frontend (Next.js)

El backend y el frontend se comunican de forma nativa a través de la red Docker compartida `red-muni`.

- **Nombre de contenedor del backend:** `muni-backend`
- **Puerto interno:** `8000`
- **URL para el Frontend en Docker:** `http://muni-backend:8000`
- **URL para el Frontend en desarrollo local (`npm run dev`):** `http://127.0.0.1:8000`

El backend no requiere claves de mapas: el frontend renderiza los mapas con
MapLibre y OpenFreeMap, y resuelve direcciones con Photon.

---

## Cuentas y Credenciales de Prueba

El comando `poblar_datos_iniciales` crea estas cuentas si no existen. Si ya existen, conserva sus credenciales actuales:

| Rol | Correo / Usuario | Contraseña | Acceso / Propósito |
| :--- | :--- | :--- | :--- |
| **Administrador** | `admin@nacimiento.cl` | `admin1234` | Panel administrativo `/admin/`, módulo admin y gestión total |
| **Director Municipal** | `director.obras@nacimiento.cl` | `director1234` | Visar conformidad técnica, cerrar tickets y generar enlaces |
| **Usuario municipal** | `carolina.vega@nacimiento.cl` | `carolina1234` | Crear observaciones y visar conformidad |
| **Usuario municipal** | `jorge.paredes@nacimiento.cl` | `jorge1234` | Crear observaciones de fiscalización en terreno |
| **Supervisor Contratista** | `losandes@nacimiento.cl` | `demo1234` | Constructora Los Andes: responder observaciones y adjuntar evidencias |
| **Supervisor Contratista** | `pavimentos@nacimiento.cl` | `demo1234` | Pavimentos Urbanos |
| **Supervisor Contratista** | `verdesur@nacimiento.cl` | `demo1234` | Servicios Integrales Verde Sur |
| **Supervisor Contratista** | `mvcentro@nacimiento.cl` | `demo1234` | Mantención Vial del Centro |

---

## Documentación Interactiva de la API (Swagger / OpenAPI 3)

El backend cuenta con documentación OpenAPI 3 generada automáticamente mediante `drf-spectacular`:

- **Swagger UI Interactivo:** [http://localhost:8000/api/docs/](http://localhost:8000/api/docs/)
- **Documentación ReDoc:** [http://localhost:8000/api/redoc/](http://localhost:8000/api/redoc/)
- **Esquema OpenAPI (JSON):** [http://localhost:8000/api/schema/](http://localhost:8000/api/schema/)
- **Panel de Administración Django:** [http://localhost:8000/admin/](http://localhost:8000/admin/)

---

## Pruebas y Tareas Programadas

### Correo y seguridad de acceso

Con `DEBUG=0` son obligatorias `SECRET_KEY`, `ALLOWED_HOSTS`, `FRONTEND_URL` y,
si se usa SMTP, `EMAIL_HOST_USER` y `EMAIL_HOST_PASSWORD`. En producción los
correos se encolan en `correos_pendientes` y Ofelia ejecuta
`python manage.py enviar_correos_pendientes` cada minuto, con reintentos y
retención de 30 días. Una cuenta se bloquea 15 minutos tras 5 intentos fallidos
de inicio de sesión, y la recuperación de contraseña permite una solicitud cada
5 minutos por cuenta.

### Asignación de áreas municipales (fase 1)

Los usuarios municipales y directores tienen una única dirección o unidad municipal,
asignable desde **Admin → Usuarios internos → Área municipal** o desde Django Admin.
Al crear o editar esas cuentas se exige un área activa. Para administradores es opcional;
los supervisores se vinculan a su empresa y no reciben un área municipal en su cuenta.
El área habitual del perfil de supervisor se conserva como un dato independiente.

La migración `usuarios.0002_usuario_area` agrega la relación sin modificar cuentas,
contraseñas, roles ni tickets existentes. No asigna áreas a partir de nombres o de
actividad histórica. Al actualizar una instalación existente:

1. Aplicar las migraciones con `docker compose exec web python manage.py migrate`
   (el arranque del contenedor también las aplica).
2. Entrar como administrador y completar el área de los directores y usuarios municipales
   señalados como pendientes en **Admin → Usuarios internos**.
3. Revisar las asignaciones antes de incorporar las restricciones de acceso de la fase 2.

Las cuentas pendientes conservan su inicio de sesión durante esta fase. No se puede
eliminar un área vinculada a usuarios o tickets; una cuenta asignada a un área
desactivada debe reasignarse a una activa al editarla. El comando de datos de prueba
completa las áreas de los funcionarios de demostración sin reemplazar asignaciones existentes.

La API administrativa devuelve `area_id` y `area: {id, nombre, activa}`. Para asignar
o cambiar un área se envía `area_id` al crear o editar el usuario. El perfil de sesión
(`/api/auth/login/` y `/api/auth/me/`) incluye los mismos datos de área.

### Acceso por área y empresa (fase 2)

El alcance se aplica en el backend antes de los filtros del usuario, tanto en la
API normal como en `/api/v1/`. Abarca listados, detalle por código o ID, actuaciones,
dashboard, reportes JSON/PDF, enlaces de consulta, archivos y notificaciones.

| Perfil | Tickets visibles | Participación |
| :--- | :--- | :--- |
| Usuario municipal | Publicados de su área activa y sus propios borradores de esa área | En los tickets que creó |
| Director municipal | Publicados de su área activa y sus propios borradores de esa área | En los tickets visibles de su área |
| Supervisor de empresa activo | Todos los publicados de su empresa | Comentarios y respuestas, aunque otro supervisor esté asignado |
| Administrador | Todas las áreas | Intervención administrativa |

La participación no reemplaza las validaciones específicas de conformidad, cierre
y reapertura de la fase 3. Un usuario municipal sin área activa o
un supervisor sin perfil activo recibe listados vacíos y no puede abrir tickets
fuera de su alcance. La autoría, una participación antigua, `is_staff` o los filtros
de búsqueda no amplían ese alcance. Un ticket ajeno devuelve 404; una intervención
sin facultad sobre un ticket visible devuelve 403. La administración técnica de
los registros de tickets en Django Admin queda reservada al rol administrador,
además de los permisos propios de Django.

Al crear un ticket, el funcionario usa su área actual; no puede enviar otra por la
API. El administrador puede seleccionar un área activa. El detalle devuelve
`puede_participar`, utilizado por el frontend para habilitar la bitácora.
Los supervisores también pueden consultar contratos y órdenes de compra de toda
su empresa, sin acceso de escritura a esos recursos. No hay nuevas migraciones en
esta fase; debe estar aplicada `usuarios.0002_usuario_area`.

Las notificaciones antiguas dejan de mostrarse si el destinatario cambia de área
o empresa y pierde acceso al ticket. Los nuevos avisos incluyen al equipo activo de la empresa y a los involucrados
que conservan acceso, junto con los destinatarios adicionales autorizados.

`/media/` se sirve por una vista con control de acceso, también fuera de DEBUG.
Los archivos de borradores son privados de su propietario y del administrador.
La consulta pública por token sigue siendo de un solo uso; los archivos incluidos
en esa consulta llevan firmas con vigencia de 15 minutos. El frontend transmite
los archivos privados usando la sesión y no los almacena en caché compartida.
En el despliegue, `/media/` debe llegar a esta vista, sin un servidor de archivos
estáticos paralelo que permita omitir la autorización.

### Conformidad, cierre y reapertura (fase 3)

El creador, el director del área y el administrador pueden dar conformidad y cerrar
un ticket visible. El indicador general `puede_dar_conformidad` se conserva por
compatibilidad, pero no concede ni retira esas facultades; tampoco las concede
`is_staff`. Los supervisores de empresa no pueden ejecutar esas acciones.

El cierre exige el estado actual `SUBSANADO_CONFORME` y su fecha de conformidad.
La reapertura solo procede desde `CERRADO`, para el administrador o para el creador
o director con `puede_reabrir`. Abre un nuevo ciclo y limpia los datos vigentes de
conformidad y cierre; las actuaciones anteriores permanecen en la bitácora.
Una respuesta de empresa no puede revertir una conformidad ni reabrir un cierre.
Se rechazan las repeticiones de conformidad, cierre y reapertura fuera de su estado
de origen, y las validaciones se ejecutan antes de modificar los datos del ticket.

El detalle devuelve `acciones_permitidas`, una lista de códigos de actuación que
determina los botones mostrados por el frontend. La validación y escritura de las
actuaciones bloquean la fila del ticket dentro de la misma transacción. No hay
nuevas migraciones en esta fase.

### Contratos, plazos y validación integrada (fases 4–6)

No se puede registrar otro contrato de una empresa mientras exista uno activo sin
finalizar, incluso si el nuevo comienza en el futuro o se envía como inactivo.
Los contratos activos tampoco pueden tener intervalos de fechas superpuestos.
Un contrato que aún no comienza se muestra como `PENDIENTE`.

En los contratos registrados solo se permiten extensiones de `fecha_termino`;
los demás datos se conservan. Las reglas se comparten entre la API y los formularios
de Django Admin. La API bloquea la empresa durante el registro o la prórroga para
volver a validar antes de guardar. El frontend permite prorrogar desde Contratos.
Se mantiene la fecha vigente, sin agregar historial de prórrogas ni reajustes por IPC.

`dias_respuesta_ticket` es informativo. Cada ticket toma los días hábiles de su
prioridad al crearse y conserva ese plazo y su contrato aunque después cambien la
configuración, la fecha de término o el contrato vigente de la empresa.

La migración `contratos.0004_alter_contrato_dias_respuesta_ticket` actualiza únicamente
el nombre y la ayuda del campo referencial. Se aplica automáticamente al arrancar
el backend. Para actualizar estas fases se deben reconstruir backend y frontend.
La validación integrada cubre prórroga, prioridad, respuesta de otro supervisor,
conformidad, cierre, reapertura, renovación y conservación del vínculo histórico.
Los roles Director y Usuario municipal se conservan separados; el frontend muestra la etiqueta Usuario municipal.

### Supervisores automáticos (fases 1–5 completadas)

Los contratos pertenecen a empresas y no tienen una asignación individual de supervisor.
La API devuelve `supervisores_empresa`, calculado desde los perfiles de esa empresa
con perfil activo, cuenta habilitada y rol de supervisor. El frontend muestra este
bloque en contratos, creación de tickets, detalle y reportes, sin selectores individuales.
Registrar un contrato sin equipo es posible, pero emitir un ticket exige al menos
un supervisor habilitado; guardar un borrador permanece permitido.

La lista se consulta de nuevo en cada petición: incorporar, desactivar o trasladar
un supervisor no exige editar el contrato. Los avisos y recordatorios toman el equipo
actual y los involucrados municipales con acceso. Los correos se deduplican sin
considerar mayúsculas con `destinatarios_notificacion`; se excluye al actor, a cuentas
inhabilitadas y a cuentas registradas sin acceso al ticket. Los destinatarios generales
sin cuenta constituyen direcciones externas expresamente configuradas por administración.

El filtro `supervisor` (y su alias `supervisor_id`) identifica al **usuario que respondió**,
por ID de usuario, RUT o nombre, usando actuaciones `respuesta_empresa`. No filtra por
la referencia individual histórica. Se aplica en listados, dashboard y reportes.
`/api/supervisores-respuesta/` ofrece el catálogo de autores con respuestas en tickets
visibles, incluidas cuentas desactivadas para permitir consultas históricas.
`respondido_por` lista esos autores en cada ticket. La bitácora de una respuesta
conserva como empresa la del ticket aunque después el supervisor cambie de empresa.

Se conserva `Ticket.supervisor` como referencia histórica opcional, sin asignarlo en
las nuevas emisiones HTTP. No es un destinatario ni concede acceso. Se retiró el campo
de `Contrato`, de sus formularios y de su API. Las cuentas con actuaciones registradas
se desactivan en lugar de borrarse, para conservar la autoría.

Migraciones de esta adaptación:
- `tickets.0004_alter_ticket_supervisor`: permite referencias individuales vacías.
- `contratos.0005_remove_contrato_supervisor`: retira la relación del contrato.
- `tickets.0005_alter_ticketactuacion_usuario`: protege los autores ante borrado de cuentas.

Deben reconstruirse backend y frontend; el arranque del backend aplica las migraciones.
Las pruebas comprueban que retirar la relación del contrato conserva el vínculo de los
tickets con sus contratos, sus referencias anteriores y los autores de las respuestas.

### Ejecución de pruebas

```bash
# Ejecutar suite de pruebas unitarias y de integración
docker compose exec web python manage.py test

# Verificación de vencimientos y recordatorios (manualmente)
docker compose exec web python manage.py revisar_vencimientos
docker compose exec web python manage.py emitir_recordatorios
```
