# Guía de Usuario — TV Recovery
## Automatización del Reproceso F_TR_Consumos_TV_D

> **Para quién es esta guía:** Una persona que llega nueva al proyecto y necesita entender qué es, cómo funciona, cómo probarlo localmente, qué queda pendiente y cómo continuar el desarrollo.

---

## 1. ¿Qué resuelve este proyecto?

La tabla `AR_PROD_HUB_DIM_VW.F_TR_Consumos_TV_D` en **Teradata** registra el consumo diario de televisión (IPTV y OTT) de todos los usuarios. Periódicamente, algunas fechas quedaban con menos de **6 millones de registros**, lo que indicaba que los datos no se habían cargado.

Antes de este proyecto, un operador detectaba el problema (a veces por un reclamo como el INC000007454029) y ejecutaba manualmente una secuencia de 5 pasos en Teradata y ControlM. El paso de rollback era especialmente delicado: si se olvidaba o ejecutaba mal, el sistema quedaba en estado inconsistente para los días siguientes.

**Este script corre automáticamente a las 07:00 todos los días**, detecta el problema si existe, y lo resuelve sin intervención humana, con rollback garantizado ante cualquier falla.

---

## 2. Pipeline de datos (dónde vive cada cosa)

```
SFTP (10.25.205.59)                     Archivos diarios en /Argentina/IPTV/CALICUX/
       ↓  [cadena previa en ControlM]
Hadoop / Hive                           trafico.gvp_iptv_calicux, gvp_ott_youbora, etc.
       ↓  [job HDP_GVP_D_QG — proceso 99]
Teradata WRK                            AR_PROD_HUB_WORK.GVP_CONSUMO_TV_WRK
       ↓  [cadena DW-HUB_EDW_CONSUMOS_TELEVISION]
Teradata final                          AR_PROD_HUB_DIM_VW.F_TR_Consumos_TV_D ← tabla que consulta el negocio
```

**Por qué falla:** El job `HDP_GVP_D_QG` tiene una ventana fija de solo D-1. Si Hadoop recibió los archivos con más de un día de retraso, esa ventana ya no los alcanza y las fechas quedan vacías en Teradata indefinidamente.

---

## 3. Árbol de decisión del script

```
07:00 — Detectar fechas con < 6M registros en F_TR_Consumos_TV_D
│
├── Sin fechas faltantes → EXIT OK (log registrado, sin acción)
│
└── Hay fechas faltantes
    │
    ├── ¿Están los datos en Hadoop?
    │
    ├── NO están en Hadoop → buscar archivos en SFTP
    │   ├── NO están en SFTP → enviar mail de alerta → EXIT (intervención manual)
    │   └── SÍ están en SFTP → descargar → cargar en Hive → continuar
    │
    └── SÍ están en Hadoop
        │
        ├── Demora ≤ 2 días → SHORT RECOVERY
        │   └── Relanzar HDP_GVP_D_QG directamente + ejecutar cadena de jobs
        │
        └── Demora > 2 días → LONG RECOVERY
            ├── Backup de parámetros en Teradata sandbox
            ├── Modificar FILTRO_ORIGEN del proceso 99
            ├── Holdear procesos auxiliares (50, 51, 100-104)
            ├── Vaciar tabla WRK
            ├── Retroceder checkpoint FECHA_inicio_FE
            ├── Lanzar HDP_GVP_D_QG en ControlM
            ├── Verificar que WRK tiene los datos
            ├── Ejecutar cadena de 7 jobs en orden
            └── Rollback completo de parámetros (SIEMPRE se ejecuta, incluso ante fallas)
```

---

## 4. Estructura del proyecto

```
tv_recovery/
│
├── main.py                     Punto de entrada — orquesta el árbol de decisión
├── requirements.txt            Dependencias Python
├── setup_teradata.sql          Script SQL a ejecutar UNA SOLA VEZ antes del primer deploy
├── teradatasql.py              Shim de compatibilidad (solo para entorno de simulación local)
│
├── config/
│   ├── config.yaml             Configuración activa (ESTE es el que lee el script)
│   └── config.yaml.example     Plantilla para producción
│   (config_test.yaml también existe — cópialo como config.yaml para pruebas locales)
│
├── modules/                    Un módulo = una responsabilidad
│   ├── detector.py             Detecta fechas con < umbral de registros en Teradata
│   ├── hadoop_checker.py       Verifica si los datos están en Hive
│   ├── sftp_handler.py         Busca y descarga archivos del SFTP
│   ├── hive_loader.py          Carga archivos descargados en Hive
│   ├── controlm_client.py      Interacción con ControlM (tiene modo mock y modo real)
│   ├── teradata_ops.py         TODAS las queries SQL — ningún otro módulo escribe SQL
│   ├── state_manager.py        Estado persistente dual (Teradata + JSON local)
│   └── notifier.py             TODOS los mails — ningún otro módulo envía mails
│
├── recovery/
│   ├── short_recovery.py       Flujo para demoras ≤ 2 días (simple, sin modificar parámetros)
│   └── long_recovery.py        Flujo completo con rollback garantizado
│
├── context/                    Documentación técnica detallada (leer antes de modificar código)
│   ├── 01_business_context.md  Qué problema resuelve y por qué
│   ├── 02_architecture.md      Cómo está estructurado el código y decisiones de diseño
│   ├── 03_data_model.md        Tablas de Teradata y Hadoop involucradas
│   └── 04_pending_work.md      Qué falta hacer y decisiones abiertas
│
├── tests/
│   ├── test_detector.py        Tests del módulo de detección
│   ├── test_state_manager.py   Tests del manejo de estado
│   └── test_teradata_ops.py    Tests de las operaciones SQL
│
├── logs/                       Log de cada ejecución — se crean automáticamente
│   └── recovery_YYYYMMDD_HHMMSS.log
│
└── guia_usuario.md             Este archivo
```

```
servicios/                      Entorno de simulación local (Docker)
│
├── docker-compose.yml          Levanta todos los servicios simulados
├── CREDENCIALES.md             Usuarios y contraseñas del entorno de pruebas
├── README.md                   Instrucciones para levantar el entorno
│
├── teradata-sim/               PostgreSQL simulando Teradata
│   └── init/                   Scripts SQL que se ejecutan al crear el contenedor
│       ├── 01_schemas.sql      Crea los schemas (ar_prod_hub_*, ar_prod_sandbox)
│       ├── 02_tables.sql       Crea todas las tablas
│       └── 03_seed.sql         Carga datos de prueba (incluye fechas con 0 registros)
│
├── hive/                       Apache Hive real
│   ├── conf/hive-site.xml
│   └── init.hql                Crea tablas y carga datos de muestra
│
├── controlm-mock/              API REST Flask que simula ControlM
│   └── app.py
│
├── sftp/                       Servidor SFTP con archivos de muestra
└── teradatasql_shim/
    └── teradatasql.py          Shim que redirige conexiones Teradata → PostgreSQL
```

---

## 5. Entorno local de simulación — cómo arrancarlo

El proyecto incluye un entorno Docker completo que simula todos los sistemas externos: Teradata, Hive, SFTP, ControlM y un servidor de mails. **No se necesita acceso a sistemas reales para desarrollar o probar.**

### Requisitos previos

- Docker Desktop para Windows (con WSL2)
- Python 3.8+ con pip

### Paso a paso

**1. Levantar los contenedores:**

```bash
cd "c:\Users\pbonafe\OneDrive - Getronics\Documents\CONECTIS\Automatización Hadoop-Teradata\servicios"
docker-compose up -d
```

Esperar ~2 minutos hasta que Hive inicialice. Verificar:

```bash
docker-compose ps
docker-compose logs hive-init   # Debe mostrar "Hive init completado OK"
```

**2. Instalar el shim de Teradata → PostgreSQL:**

```bash
# Desde la raíz del repositorio
copy servicios\teradatasql_shim\teradatasql.py tv_recovery\teradatasql.py
```

Este archivo intercepta `import teradatasql` y redirige las conexiones a PostgreSQL transparentemente. El proyecto no requiere ningún cambio de código.

**3. Activar la configuración de pruebas:**

```bash
copy tv_recovery\config\config_test.yaml tv_recovery\config\config.yaml
```

El `config_test.yaml` ya tiene todo apuntando a los servicios Docker.

**4. Instalar dependencias Python:**

```bash
cd tv_recovery
pip install -r requirements.txt
pip install psycopg2-binary   # Extra solo para el entorno de simulación
```

**5. Ejecutar el script:**

```bash
cd tv_recovery
python main.py
```

**6. Ver los resultados:**

| Qué ver | Dónde |
|---------|-------|
| Log de ejecución | `tv_recovery/logs/recovery_YYYYMMDD_HHMMSS.log` |
| Mails enviados | http://localhost:8025 (MailHog web UI) |
| Estado en Teradata (PostgreSQL) | `SELECT * FROM ar_prod_sandbox.tv_recovery_log ORDER BY fecha_ejecucion DESC;` |
| Hive Web UI | http://localhost:10002 |
| ControlM mock health | http://localhost:8443/automation-api/health |

---

## 6. Escenario de prueba por defecto

Al levantar Docker, el estado inicial es:

| Elemento | Estado inicial |
|----------|---------------|
| `F_TR_Consumos_TV_D` | 200 registros por fecha, **excepto hoy-5 y hoy-4 (0 registros)** |
| `GVP_CONSUMO_TV_WRK` | Vacía |
| `PARAMETROS_TRANSFERENCIA_GENERICA` | 10 procesos configurados (99, 50, 51, 100-104, 142, 143) |
| `LOG_PROCESO_ULTIMA_EJECUCION` | Checkpoint proceso 291486 = ayer |
| Hive `gvp_iptv_calicux` | Datos para D-1 a D-6 (incluye D-4 y D-5) |

**Resultado esperado al correr `python main.py`:**
1. Detector encuentra hoy-5 y hoy-4 con 0 registros (umbral en test: 100)
2. Hadoop checker confirma que los datos sí están en Hive
3. Se clasifica como **LONG RECOVERY** (>2 días de antigüedad)
4. Ejecuta: backup → modificar parámetros → vaciar WRK → actualizar checkpoint → lanzar job → ejecutar cadena → **rollback completo**
5. Mail de resultado visible en http://localhost:8025

### Variantes para probar otros escenarios

**Probar SHORT RECOVERY** (datos de ayer o anteayer faltantes):
```sql
-- Conectar a PostgreSQL: psql -h localhost -U tvrecovery -d teradata_sim
DELETE FROM ar_prod_hub_dim_vw.f_tr_consumos_tv_d
WHERE fecha_inicio_consumo_tv_id = to_char(CURRENT_DATE - 1, 'YYYYMMDD')::INT;
```

**Probar path SFTP** (datos no están en Hive):
```sql
-- En Beeline: beeline -u 'jdbc:hive2://localhost:10000/trafico'
DELETE FROM trafico.gvp_iptv_calicux WHERE day IN (
    CAST(date_format(date_sub(current_date(), 5), 'yyyyMMdd') AS INT),
    CAST(date_format(date_sub(current_date(), 4), 'yyyyMMdd') AS INT)
);
-- Repetir para gvp_ott_youbora, gvp_iptv_users, gvp_ott_users
```

**Resetear el entorno:**
```bash
docker-compose down -v    # Borra volúmenes
docker-compose up -d      # Recrea desde cero con datos fresh
```

---

## 7. Credenciales del entorno de simulación

| Servicio | Host | Puerto | Usuario | Contraseña |
|----------|------|--------|---------|------------|
| PostgreSQL (Teradata sim) | localhost | 5432 | tvrecovery | tv_recovery_pass_2024 |
| Hive (HiveServer2) | localhost | 10000 | hive | *(sin contraseña)* |
| SFTP | localhost | 2222 | TZ000212 | sftp_test_123 |
| ControlM mock API | localhost | 8443 | ctmadmin | ctm_mock_pass_2024 |
| MailHog SMTP | localhost | 2525 | *(sin auth)* | *(sin auth)* |

> Estas credenciales son **solo para desarrollo local**. No usar en producción.

---

## 8. Tablas clave en Teradata (producción)

### Tabla que monitorea el negocio

```sql
-- Query de control — detecta fechas con datos insuficientes
SELECT fecha_id, COUNT(Fecha_Inicio_Consumo_TV_ID) as cant
FROM AR_PROD_HUB_DIM_VW.D_CALENDARIO D
LEFT JOIN AR_PROD_HUB_DIM_VW.F_TR_Consumos_TV_D f
  ON f.Fecha_Inicio_Consumo_TV_ID = d.fecha_id
WHERE fecha_id BETWEEN CURRENT_DATE - 20 AND CURRENT_DATE - 2
GROUP BY 1
HAVING cant < 6000000;
```

### Tabla de parámetros del job (la que modifica el recovery)

`AR_PROD_HUB_DATA.PARAMETROS_TRANSFERENCIA_GENERICA`

| Proceso ID | Qué hace | Acción del recovery |
|------------|----------|---------------------|
| 99 | Carga GVP_CONSUMO_TV (la principal) | Se modifica el `FILTRO_ORIGEN` para apuntar a fechas específicas |
| 142 | Carga GVP_PURCHASES_WRK | Solo se relanza, no se modifica |
| 143 | Carga GVP_PRODUCTS_WRK | Solo se relanza, no se modifica |
| 50, 51, 100-104 | Otras tablas que NO deben tocarse | Se "holdean" cambiando `AGRUPADOR_CD` a `HDP_GVP_D_QG_HOLD` |

### Tabla de checkpoint

`AR_PROD_HUB_LOG.LOG_PROCESO_ULTIMA_EJECUCION` — proceso ID `291486`

El campo `FECHA_inicio_FE` usa el formato **`1YYMMDD`** (propietario del sistema):
- `27/12/2024` → `1241227`
- `05/05/2025` → `1250505`

Durante el recovery se **retrocede** este valor al día anterior a la fecha más antigua a reprocesar. Al finalizar, el rollback lo restaura.

### Tabla de estado del recovery

`AR_PROD_SANDBOX.TV_RECOVERY_LOG` — creada por `setup_teradata.sql`

```sql
-- Monitoreo de ejecuciones
SELECT EXECUTION_ID, FECHA_EJECUCION, ESTADO, TIPO_RECOVERY, FECHAS_FALTANTES
FROM AR_PROD_SANDBOX.TV_RECOVERY_LOG
ORDER BY FECHA_EJECUCION DESC;

-- Detectar ejecuciones incompletas (requieren atención)
SELECT * FROM AR_PROD_SANDBOX.TV_RECOVERY_LOG
WHERE ESTADO IN (
    'PARAMETROS_MODIFICADOS', 'WRK_VACIADA', 'CHECKPOINT_ACTUALIZADO',
    'JOB_LANZADO', 'WRK_VALIDADA', 'CADENA_EJECUTADA'
)
ORDER BY FECHA_EJECUCION DESC;
```

---

## 9. Estados del proceso (StateManager)

El estado se guarda en **dos lugares simultáneos**: Teradata Y un archivo JSON local (`/tmp/tv_recovery/state/state_{ID}.json`). Si uno falla, el otro sirve de fallback.

| Estado | Qué significa | ¿Requiere rollback si se interrumpe? |
|--------|---------------|--------------------------------------|
| `INICIADO` | Recovery comenzó | No |
| `BACKUP_OK` | Backups creados en sandbox | No |
| `PARAMETROS_MODIFICADOS` | Teradata fue modificado | **SÍ** |
| `WRK_VACIADA` | WRK vaciada | **SÍ** |
| `CHECKPOINT_ACTUALIZADO` | FECHA_inicio_FE modificado | **SÍ** |
| `JOB_LANZADO` | Job corriendo en ControlM | **SÍ** |
| `WRK_VALIDADA` | WRK tiene los datos correctos | **SÍ** |
| `CADENA_EJECUTADA` | Jobs de cadena ejecutados | **SÍ** |
| `ROLLBACK_OK` | Parámetros restaurados | No |
| `FINALIZADO` | Proceso completo | No |
| `ERROR_CON_ROLLBACK_OK` | Hubo error pero el sistema quedó limpio | No |
| `ERROR_SIN_ROLLBACK` | **Estado crítico** — intervención manual urgente | N/A |

Si el script se interrumpe en un estado "SÍ", la **próxima ejecución detecta automáticamente** el estado incompleto y ejecuta el rollback antes de continuar.

---

## 10. Módulo ControlM — Estado actual y cómo integrarlo

El módulo `modules/controlm_client.py` tiene **dos modos**:

### Modo mock (activo por defecto)

`mock_mode: true` en `config.yaml` — simula todas las llamadas internamente sin conectarse a ControlM. Está activo porque la API real de ControlM aún no está documentada.

### Modo real (pendiente de implementar)

Cuando llegue la documentación de la API REST de ControlM, implementar solo estos tres métodos en `controlm_client.py`:

```python
def _lanzar_job_real(self) -> Optional[str]:
    # POST al endpoint de ControlM para ejecutar HDP_GVP_D_QG
    # Retornar el run_id del job lanzado

def _monitorear_job_real(self, run_id: str) -> bool:
    # GET polling del estado del job
    # Manejar reintentos ante error code 9134 (timeout DataStage)
    # Respetar self.max_reintentos y self.timeout

def _lanzar_job_cadena_real(self, nombre_job: str) -> bool:
    # Lanzar un job individual de DW-HUB_EDW_CONSUMOS_TELEVISION
    # Esperar a que termine antes de retornar
```

Luego cambiar `mock_mode: false` en `config.yaml`. **El resto del código no necesita modificarse** — la interfaz pública (`lanzar_job`, `monitorear_job`, `lanzar_job_cadena`) no cambia.

**Contacto:** Equipo de DataStage / infraestructura ControlM para obtener la documentación de la API.

### Mock server Docker (alternativa al modo mock interno)

También existe un mock server en el contenedor Docker (`servicios/controlm-mock/`) que simula la API REST real. Para usarlo:
- Cambiar `mock_mode: false` en `config_test.yaml`
- El servidor Flask corre en `http://localhost:8443/automation-api`
- Simula: `/session/login`, `/run/job`, `/run/jobs/status`

---

## 11. Qué está completo y qué falta

### Completo ✅

- Árbol de decisión completo (`main.py`)
- Detección de fechas faltantes (`detector.py`)
- Verificación en Hadoop (`hadoop_checker.py`)
- Manejo de SFTP (`sftp_handler.py`)
- Carga en Hive (`hive_loader.py`)
- Todas las operaciones SQL de Teradata (`teradata_ops.py`)
- Manejo de estado con doble persistencia (`state_manager.py`)
- Notificaciones por mail HTML (`notifier.py`)
- Short recovery (`short_recovery.py`)
- Long recovery con rollback garantizado (`long_recovery.py`)
- ControlM en modo mock (`controlm_client.py`)
- Setup SQL (`setup_teradata.sql`)
- Entorno de simulación Docker completo (`servicios/`)
- Tests parciales (`tests/`)

### Pendiente ⏳ (en orden de prioridad)

**1. Implementación real de la API de ControlM** — BLOQUEANTE para producción
- Ver sección 10 de esta guía
- Archivo: `modules/controlm_client.py`
- Requiere documentación del equipo de DataStage

**2. Ajuste de nombres de archivos SFTP** — confirmar con área técnica
- Archivo: `modules/sftp_handler.py`, método `buscar_archivos_por_fechas()`
- La búsqueda actual usa: `fecha_str in nombre_archivo` (genérico)
- Confirmar el formato real: ¿`CALICUX_20250417_001.csv`? ¿Otro?

**3. Ajuste de tabla destino en Hive** — confirmar con área técnica
- Archivo: `modules/hive_loader.py`, método `_determinar_tabla_destino()`
- Confirmar: ¿`CALICUX_*` → `gvp_iptv_calicux`? ¿`YOUBORA_*` → `gvp_ott_youbora`?

**4. Tests unitarios faltantes**
- `tests/test_long_recovery.py` — especialmente: ¿el rollback se ejecuta si falla la cadena?
- Tests de casos borde en `test_detector.py`: fin de mes, fin de año
- Ver `context/04_pending_work.md` para la lista completa

**5. Argumentos de línea de comandos** — opcional, mejora operativa
- `--dry-run`: detectar fechas sin ejecutar recovery
- `--force-dates 20250417 20250418`: forzar reproceso de fechas específicas
- Archivo: `main.py` con `argparse`

**6. Validación de accesos antes del deploy en producción**
- Acceso SFTP programático desde el servidor donde correrá el script
- Acceso a Hive desde ese servidor (pyhive + thrift)
- Permisos en Teradata: `CREATE TABLE` en `AR_PROD_SANDBOX`, `UPDATE` en `AR_PROD_HUB_DATA` y `AR_PROD_HUB_LOG`

**7. Deploy en Rundeck**
```
Schedule:          0 0 7 * * ?   (todos los días a las 07:00)
Command:           python /ruta/al/proyecto/tv_recovery/main.py
Working Directory: /ruta/al/proyecto/tv_recovery/
```

---

## 12. Reglas de diseño — qué NO cambiar sin consultar

Estas convenciones son fundamentales. Romperlas introduce bugs difíciles de detectar:

| Regla | Por qué |
|-------|---------|
| Toda query SQL vive en `teradata_ops.py` | Facilita testing y auditoría |
| Todo mail pasa por `notifier.py` | Centraliza el control de notificaciones |
| El estado se escribe SIEMPRE en Teradata + JSON | Si uno falla, el otro es el fallback |
| Cada módulo recibe `config: dict` como parámetro | Ningún módulo lee `config.yaml` directamente |
| Ningún módulo de `modules/` importa a otro módulo de `modules/` | Evita dependencias circulares |
| La interfaz pública de `controlm_client.py` no cambia | El resto del código la usa sin saber si es mock o real |

### Lo que NO hay que cambiar sin consultar al negocio

- La lógica del árbol de decisión en `main.py` — fue validada con el equipo
- El orden de los pasos del rollback en `teradata_ops.py` — tiene dependencias de negocio
- Los IDs de procesos en `config.yaml` (99, 142, 143 para recovery; 50, 51, 100-104 para holdear)
- El formato de fecha `1YYMMDD` de `FECHA_inicio_FE` — es un formato propietario del sistema

---

## 13. Rollback de emergencia (intervención manual)

Si el script falla con estado `ERROR_SIN_ROLLBACK`, ejecutar en Teradata en este orden:

```sql
-- Paso 1: Restaurar FILTRO_ORIGEN del proceso 99
UPDATE AR_PROD_HUB_DATA.PARAMETROS_TRANSFERENCIA_GENERICA
SET FILTRO_ORIGEN = 'And Fecha between (Current_Date - 2) / 1 + 19000000 AND (Current_Date - 1) / 1 + 19000000'
WHERE Transferencia_ID = 99;

-- Paso 2: Restaurar AGRUPADOR_CD de los procesos holdeados
UPDATE AR_PROD_HUB_DATA.PARAMETROS_TRANSFERENCIA_GENERICA
SET AGRUPADOR_CD = 'HDP_GVP_D_QG'
WHERE Transferencia_ID IN (100, 101, 102, 103, 104, 51, 50);

-- Paso 3: Vaciar la tabla WRK
DELETE FROM AR_PROD_HUB_WORK.GVP_CONSUMO_TV_WRK;

-- Paso 4: Restaurar FECHA_inicio_FE (obtener el valor del backup primero)
SELECT FECHA_inicio_FE
FROM AR_PROD_SANDBOX.LOG_PROCESO_ULTIMA_EJECUCION_BKP_<EXECUTION_ID>
WHERE PROCESO_ID = 291486;

UPDATE AR_PROD_HUB_LOG.LOG_PROCESO_ULTIMA_EJECUCION
SET FECHA_inicio_FE = <VALOR_OBTENIDO_ARRIBA>
WHERE PROCESO_ID = 291486;

-- Verificar que todo quedó bien
SELECT FILTRO_ORIGEN FROM AR_PROD_HUB_DATA.PARAMETROS_TRANSFERENCIA_GENERICA WHERE Transferencia_ID = 99;
SELECT AGRUPADOR_CD FROM AR_PROD_HUB_DATA.PARAMETROS_TRANSFERENCIA_GENERICA WHERE Transferencia_ID IN (50,51,100,101,102,103,104);
SELECT FECHA_inicio_FE FROM AR_PROD_HUB_LOG.LOG_PROCESO_ULTIMA_EJECUCION WHERE PROCESO_ID = 291486;
```

---

## 14. Contactos y restricciones operativas

| Tema | Contacto / Dato |
|------|-----------------|
| Incidentes originales que motivaron el proyecto | INC000007454029, INC000007481260 |
| Quién reportó el problema | Gladys Weber |
| API de ControlM (pendiente) | Equipo de DataStage |
| Ventana crítica | El reproceso debe completarse antes de las 12:00 |
| Si corre después de las 12:00 | Holdear la cadena completa `DW-HUB_EDW_CONSUMOS_TELEVISION` manualmente |
| Job con predecesores | `HDP_GVP_D_QG` tiene predecesores del sistema Movistar Play que deben completarse primero |
| Scheduler en producción | Rundeck, 07:00 todos los días |

---

## 15. Preguntas frecuentes

**¿Qué pasa si el script se interrumpe a mitad del proceso?**
La próxima ejecución detecta automáticamente el estado incompleto (en Teradata o en el JSON de fallback), ejecuta el rollback de la ejecución anterior, y recién entonces empieza el nuevo proceso.

**¿Qué pasa si el rollback también falla?**
El script envía un mail con estado `ERROR_SIN_ROLLBACK` que incluye instrucciones de intervención manual. Ver sección 13 de esta guía.

**¿Por qué se holdean los procesos 50, 51, 100-104?**
Forman parte del mismo job `HDP_GVP_D_QG` pero escriben en otras tablas que no deben tocarse durante el reproceso. Al cambiar su `AGRUPADOR_CD` a `HDP_GVP_D_QG_HOLD`, el job los ignora porque solo procesa registros con `AGRUPADOR_CD = 'HDP_GVP_D_QG'`.

**¿Por qué se retrocede `FECHA_inicio_FE`?**
Es el checkpoint del job: le dice "ya procesé hasta esta fecha". Si no se retrocede al día anterior a la fecha más antigua a reprocesar, el job asume que esas fechas ya fueron procesadas y las saltea.

**¿Cómo se diferencia SHORT de LONG recovery?**
Si la fecha más antigua faltante tiene ≤ 2 días de antigüedad, el job diario puede alcanzarla con su ventana habitual (SHORT, más simple). Si tiene > 2 días, la ventana no los alcanza y hay que modificar el filtro temporalmente (LONG, con rollback completo).

**¿Por qué no se crean procesos 99_recovery en DataStage?**
Se evaluó pero se descartó: los procesos de DataStage hacen más que solo la query visible (manejo de tipos, generación de ID_SUBROGADO, logging). Replicar esa lógica en Python introduce riesgo de inconsistencias silenciosas. Automatizar la WA existente es más seguro.

**¿Por qué el rollback vacía la WRK?**
La WRK es una tabla de staging compartida. Si se deja con datos del reproceso, el job diario siguiente puede duplicar datos o saltearse fechas.

**¿Las tablas de backup se limpian automáticamente?**
No. Cada ejecución crea `AR_PROD_SANDBOX.PARAMETROS_TRANSFERENCIA_GENERICA_BKP_{ID}` y `AR_PROD_SANDBOX.LOG_PROCESO_ULTIMA_EJECUCION_BKP_{ID}`. Hay que eliminarlas manualmente o integrarlas a un proceso de cleanup periódico.

---

## 16. Comandos de referencia rápida

```bash
# Levantar entorno de simulación
cd servicios && docker-compose up -d

# Verificar estado del entorno
docker-compose ps

# Ver logs de Hive (debe decir "Hive init completado OK")
docker-compose logs hive-init

# Instalar el shim (una sola vez)
copy servicios\teradatasql_shim\teradatasql.py tv_recovery\teradatasql.py

# Activar config de pruebas (una sola vez)
copy tv_recovery\config\config_test.yaml tv_recovery\config\config.yaml

# Ejecutar el script
cd tv_recovery && python main.py

# Ver los últimos logs
dir logs\ /od
type logs\recovery_YYYYMMDD_HHMMSS.log

# Detener el entorno (conserva datos)
cd servicios && docker-compose stop

# Resetear el entorno completamente
cd servicios && docker-compose down -v && docker-compose up -d

# Conectar a PostgreSQL (Teradata simulado)
psql -h localhost -U tvrecovery -d teradata_sim

# Ver mails enviados
start http://localhost:8025

# Ver Hive Web UI
start http://localhost:10002
```

---

*Esta guía fue preparada en mayo 2026 para facilitar la transición del proyecto a un nuevo equipo de desarrollo con agentes Claude.*
