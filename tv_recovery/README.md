# TV Recovery — Automatización del reproceso F_TR_Consumos_TV_D

## ¿Qué es este proyecto?

Este proyecto automatiza un proceso que antes se ejecutaba **manualmente** cada vez que se detectaba una falla en la carga de datos de consumo de televisión desde Hadoop hacia Teradata.

La tabla de destino es `F_TR_Consumos_TV_D` en Teradata. Cuando esta tabla tiene fechas con menos de 6 millones de registros, significa que algo falló en el pipeline de carga y los datos están incompletos.

Antes de este proyecto, un operador debía detectar el problema (a veces por un reclamo de usuario), identificar la causa, y ejecutar una secuencia de pasos manuales en Teradata y ControlM para recuperar los datos. El proceso era propenso a errores humanos, y tenía un paso de "rollback" especialmente delicado que, si se olvidaba o ejecutaba mal, dejaba el sistema en estado inconsistente.

Este script corre automáticamente a las 07:00 todos los días, detecta el problema si existe, y lo resuelve sin intervención humana.

---

## El problema que resuelve

### Pipeline de datos

```
Archivos en SFTP (10.25.205.59)
        ↓
   Tablas en Hadoop/Hive
   (trafico.gvp_iptv_calicux, gvp_ott_youbora, etc.)
        ↓
   Job HDP_GVP_D_QG en ControlM/DataStage
   (procesos 99, 142, 143)
        ↓
   Tablas WRK en Teradata
   (GVP_CONSUMO_TV_WRK, GVP_PURCHASES_WRK, GVP_PRODUCTS_WRK)
        ↓
   Cadena de jobs de transformación
   (GVP_Consumos_LIVE_WRK → ... → F_TR_Consumos_TV_D)
        ↓
   Tabla final consultada por usuarios
   (AR_PROD_HUB_DIM_VW.F_TR_Consumos_TV_D)
```

### Por qué falla

El job `HDP_GVP_D_QG` corre diariamente y tiene una **ventana muy corta**: solo trae de Hadoop los datos del día anterior (`Current_Date - 2` a `Current_Date - 1`). Si Hadoop se atrasó más de un día en recibir los archivos, esa ventana no los captura y las fechas quedan vacías en Teradata.

---

## Árbol de decisión del script

```
07:00 - Detectar fechas con < 6M registros en F_TR_Consumos_TV_D
│
├── Sin fechas faltantes → terminar OK, log registrado
│
└── Hay fechas faltantes
    │
    ├── Verificar si los datos están en Hadoop
    │
    ├── NO están en Hadoop → buscar archivos en SFTP
    │   ├── NO están en SFTP → enviar mail de alerta
    │   │                       "Iniciar ticket al área técnica"
    │   │                       → terminar (intervención manual requerida)
    │   │
    │   └── SÍ están en SFTP → descargar y cargar en Hive → continuar
    │
    └── SÍ están en Hadoop
        │
        ├── Demora ≤ 2 días → SHORT RECOVERY
        │   └── Relanzar HDP_GVP_D_QG directamente
        │       └── Ejecutar cadena de jobs
        │
        └── Demora > 2 días → LONG RECOVERY
            ├── Backup de parámetros en Teradata
            ├── Modificar FILTRO_ORIGEN (proceso 99) con fechas específicas
            ├── Holdear procesos auxiliares (50, 51, 100-104)
            ├── Vaciar tabla WRK
            ├── Actualizar checkpoint FECHA_inicio_FE
            ├── Lanzar HDP_GVP_D_QG en ControlM
            ├── Verificar que WRK tiene los datos correctos
            ├── Ejecutar cadena de jobs en orden
            └── Rollback completo de parámetros (garantizado incluso ante fallas)
```

---

## Estructura del proyecto

```
tv_recovery/
│
├── config/
│   └── config.yaml           # ← ÚNICO ARCHIVO QUE HAY QUE EDITAR ANTES DE USAR
│
├── modules/
│   ├── detector.py           # Detecta fechas faltantes en Teradata
│   ├── hadoop_checker.py     # Verifica datos en Hive
│   ├── sftp_handler.py       # Busca y descarga archivos del SFTP
│   ├── hive_loader.py        # Carga archivos en Hive
│   ├── controlm_client.py    # Interacción con ControlM (+ modo mock)
│   ├── teradata_ops.py       # Todas las operaciones SQL sobre Teradata
│   ├── state_manager.py      # Manejo de estado y garantía de rollback
│   └── notifier.py           # Envío de mails de notificación
│
├── recovery/
│   ├── short_recovery.py     # Flujo para demoras ≤ 2 días
│   └── long_recovery.py      # Flujo completo para demoras > 2 días
│
├── main.py                   # Punto de entrada, árbol de decisión
├── setup_teradata.sql        # Script SQL de setup inicial (ejecutar una vez)
├── requirements.txt          # Dependencias Python
└── logs/                     # Logs de cada ejecución (se crean automáticamente)
```

---

## Descripción detallada de cada módulo

### `main.py` — Punto de entrada y árbol de decisión

Es el orquestador principal. Se encarga de inicializar todas las conexiones, detectar si hay una ejecución previa interrumpida y ejecutar rollback si es necesario, recorrer el árbol de decisión completo, y delegar cada rama a los módulos correspondientes. No contiene lógica de negocio propia: toda la lógica está en los módulos especializados.

Se ejecuta con: `python main.py`

---

### `config/config.yaml` — Configuración centralizada

Contiene todos los parámetros configurables del sistema. Es el único archivo que varía entre entornos. Las secciones principales son:

- `teradata`: Credenciales de conexión a Teradata
- `sftp`: Host, usuario y rutas del servidor SFTP
- `hive`: Conexión a Hadoop/Hive
- `controlm`: URL de la API y nombre del job
- `notificaciones`: SMTP y lista de destinatarios
- `recovery`: Umbrales (6M registros, 2 días para short/long, timeouts)
- `procesos`: IDs de los procesos de transferencia (99, 142, 143 para recovery; 50, 51, 100-104 para holdear)
- `tablas`: Nombres completos de todas las tablas involucradas
- `cadena_jobs`: Orden de ejecución de los jobs de transformación

---

### `modules/detector.py` — Detección de fechas faltantes

Consulta Teradata para identificar qué fechas tienen menos de 6 millones de registros en `F_TR_Consumos_TV_D`. Revisa los últimos 20 días hacia atrás.

Métodos principales:
- `detectar_fechas_faltantes()` → retorna la lista de fechas problemáticas y el tipo de recovery (`SHORT`, `LONG` o `NONE`)
- `construir_filtro_origen()` → genera el string SQL `And Fecha in (20250417, 20250422)` que se usa para parametrizar el job
- `calcular_fecha_inicio_fe()` → convierte una fecha YYYYMMDD al formato `1YYMMDD` que usa el checkpoint del job (por ejemplo: `20250629` → `1250628`, día anterior)

---

### `modules/hadoop_checker.py` — Verificación en Hive

Consulta las tablas fuente de Hadoop (`trafico.gvp_iptv_calicux`, `gvp_ott_youbora`, `gvp_iptv_users`, `gvp_ott_users`) para verificar si los datos de las fechas faltantes ya están disponibles. Si no están en Hadoop, de nada sirve lanzar el job de transferencia: primero hay que resolver el problema upstream (SFTP → Hive).

---

### `modules/sftp_handler.py` — Manejo del SFTP

Se conecta al servidor SFTP `TZ000212@10.25.205.59` usando la librería `paramiko` y busca/descarga los archivos de las fechas faltantes desde `/Argentina/IPTV/CALICUX/`. La búsqueda de archivos se hace por nombre: busca archivos que contengan la fecha en formato YYYYMMDD.

**Nota:** La lógica de matching puede necesitar ajuste según la convención de nombres de los archivos reales.

---

### `modules/hive_loader.py` — Carga en Hive

Toma los archivos descargados del SFTP y los carga en las tablas de Hive correspondientes usando `LOAD DATA LOCAL INPATH`. La tabla destino se determina por el nombre del archivo (CALICUX → `gvp_iptv_calicux`, YOUBORA → `gvp_ott_youbora`, etc.).

---

### `modules/controlm_client.py` — Cliente de ControlM

Abstrae toda la interacción con ControlM. Tiene dos modos:

**Modo mock** (`mock_mode: true` en config.yaml): Simula todas las llamadas sin conectarse realmente. Es el modo activo por defecto porque la API de ControlM aún no está documentada.

**Modo real** (`mock_mode: false`): Llama a la API REST de ControlM. Los métodos reales están marcados con `TODO` y deben implementarse cuando llegue la documentación de la API. El resto del código no necesita modificarse.

Métodos principales:
- `lanzar_job()` → lanza `HDP_GVP_D_QG` y retorna el `run_id`
- `monitorear_job()` → espera hasta que el job termine, con reintentos automáticos ante error code 9134 (timeout de DataStage)
- `lanzar_job_cadena()` → lanza un job individual de la cadena y espera que termine

---

### `modules/teradata_ops.py` — Operaciones SQL en Teradata

Concentra todas las queries SQL que el proceso ejecuta sobre Teradata. Ningún otro módulo escribe SQL directamente. Cada operación es una función nombrada que loguea lo que hace.

Grupos de operaciones:

**Backups** (antes de modificar nada): crean copias de seguridad en el schema sandbox con el `execution_id` en el nombre, para poder auditar o recuperar manualmente si algo falla.

**Modificaciones** (durante el recovery):
- `actualizar_filtro_origen()` → cambia el filtro del proceso 99 a las fechas específicas
- `holdear_procesos()` → cambia `AGRUPADOR_CD` de los procesos 50, 51, 100-104 a `HDP_GVP_D_QG_HOLD` para que el job los ignore
- `vaciar_wrk()` → vacía `GVP_CONSUMO_TV_WRK`
- `actualizar_fecha_inicio_fe()` → mueve el checkpoint al día anterior a la fecha más antigua a reprocesar

**Rollback** (al finalizar o ante cualquier error): `ejecutar_rollback_completo()` restaura en orden: FILTRO_ORIGEN, AGRUPADOR_CD, WRK, FECHA_inicio_FE. Intenta cada paso de forma independiente para maximizar la recuperación incluso si alguno falla individualmente.

---

### `modules/state_manager.py` — Manejo de estado

Es el módulo más crítico del sistema. Registra el estado del proceso en **dos lugares simultáneamente**: una tabla en Teradata (`AR_PROD_SANDBOX.TV_RECOVERY_LOG`) y un archivo JSON local (`/tmp/tv_recovery/state/state_{ID}.json`). Si Teradata no está disponible, el JSON funciona como fallback.

Si el script se interrumpe a mitad del proceso, la próxima ejecución puede detectar que quedó algo incompleto y ejecutar el rollback antes de continuar. Sin esto, los parámetros de Teradata podrían quedar en estado inconsistente indefinidamente.

Estados del proceso en orden:

```
INICIADO
BACKUP_OK
PARAMETROS_MODIFICADOS   ← desde acá, una interrupción requiere rollback
WRK_VACIADA
CHECKPOINT_ACTUALIZADO
JOB_LANZADO
WRK_VALIDADA
CADENA_EJECUTADA
ROLLBACK_OK
FINALIZADO
ERROR_CON_ROLLBACK_OK    ← hubo error pero el sistema quedó limpio
ERROR_SIN_ROLLBACK       ← estado crítico, requiere intervención manual urgente
```

---

### `modules/notifier.py` — Notificaciones por mail

Envía mails HTML en cuatro escenarios:

| Escenario | Cuándo |
|-----------|--------|
| 🔄 Inicio de recovery | Al detectar fechas faltantes y comenzar el proceso |
| ⚠️ Archivos no encontrados | Cuando los archivos no están en SFTP y se necesita un ticket |
| ❌ Error | Ante cualquier falla, indicando si el rollback fue exitoso o no |
| ✅ Finalización exitosa | Al terminar, con resumen de fechas procesadas y duración |

El mail de error cuando el rollback falló incluye instrucciones de intervención manual paso a paso.

---

### `recovery/short_recovery.py` — Recovery corto (≤ 2 días)

Se usa cuando las fechas faltantes tienen a lo sumo 2 días de antigüedad y los datos ya están en Hadoop. Simplemente relanza `HDP_GVP_D_QG` directamente y luego ejecuta la cadena de jobs. No modifica ningún parámetro de Teradata, por lo que no requiere rollback. Es el flujo más simple y seguro.

---

### `recovery/long_recovery.py` — Recovery largo (> 2 días)

Se usa cuando alguna fecha faltante tiene más de 2 días de antigüedad. En este caso el job diario ya no puede alcanzar esas fechas con su ventana normal, por lo que hay que modificar los parámetros temporalmente.

Implementa la secuencia completa de la WA original: backup → modificar parámetros → vaciar WRK → actualizar checkpoint → lanzar job → verificar → ejecutar cadena → rollback.

**Garantía de rollback:** Cualquier excepción en cualquier paso es capturada por `_manejar_error()`, que ejecuta el rollback antes de notificar. Los parámetros de Teradata siempre quedan en estado consistente.

---

## Setup e instalación

### Requisitos

- Python 3.8+
- Acceso a Teradata (driver `teradatasql`)
- Acceso a Hive (librería `pyhive`)
- Acceso SFTP programático desde el servidor
- Servidor de mail SMTP

### Instalación

```bash
git clone <repo_url>
cd tv_recovery
pip install -r requirements.txt
```

Editar `config/config.yaml` con las credenciales reales.

### Setup en Teradata (una sola vez)

```sql
-- Ver setup_teradata.sql para el script completo
CREATE MULTISET TABLE AR_PROD_SANDBOX.TV_RECOVERY_LOG (
    EXECUTION_ID     VARCHAR(50),
    FECHA_EJECUCION  TIMESTAMP(0),
    ESTADO           VARCHAR(50),
    FECHAS_FALTANTES VARCHAR(500),
    DETALLE          VARCHAR(2000),
    TIPO_RECOVERY    VARCHAR(20)
) PRIMARY INDEX (EXECUTION_ID);
```

### Configuración en Rundeck

```
Schedule:           0 0 7 * * ?   (todos los días a las 07:00)
Command:            python /ruta/al/proyecto/tv_recovery/main.py
Working Directory:  /ruta/al/proyecto/tv_recovery/
```

---

## Monitoreo en Teradata

```sql
-- Últimas ejecuciones
SELECT EXECUTION_ID, FECHA_EJECUCION, ESTADO, TIPO_RECOVERY, FECHAS_FALTANTES
FROM AR_PROD_SANDBOX.TV_RECOVERY_LOG
ORDER BY FECHA_EJECUCION DESC;

-- Ejecuciones incompletas (requieren atención)
SELECT * FROM AR_PROD_SANDBOX.TV_RECOVERY_LOG
WHERE ESTADO IN (
    'PARAMETROS_MODIFICADOS', 'WRK_VACIADA', 'CHECKPOINT_ACTUALIZADO',
    'JOB_LANZADO', 'WRK_VALIDADA', 'CADENA_EJECUTADA'
)
ORDER BY FECHA_EJECUCION DESC;
```

---

## Integración pendiente: API de ControlM

El módulo `controlm_client.py` corre en modo mock por defecto. Para activar la integración real:

1. Obtener documentación de la API REST de ControlM
2. Implementar los métodos marcados con `TODO` en `controlm_client.py`
3. Cambiar `mock_mode: false` en `config.yaml`

El resto del código no necesita modificarse.

---

## Preguntas frecuentes

**¿Qué pasa si el script se interrumpe a mitad del proceso?**
La próxima ejecución detecta automáticamente el estado incompleto en Teradata (o en el JSON de fallback), ejecuta el rollback de la ejecución anterior, y recién entonces empieza el nuevo proceso.

**¿Qué pasa si el rollback también falla?**
El script envía un mail con estado `ERROR_SIN_ROLLBACK` que incluye instrucciones para el rollback manual. El script `setup_teradata.sql` tiene las queries de rollback manual listas para copiar y ejecutar.

**¿Por qué se holdean los procesos 50, 51, 100-104?**
Forman parte del mismo job `HDP_GVP_D_QG` pero escriben en otras tablas que no queremos tocar durante el reproceso. Al cambiar su `AGRUPADOR_CD` a `HDP_GVP_D_QG_HOLD`, el job los ignora porque lee solo los registros con `AGRUPADOR_CD = 'HDP_GVP_D_QG'`.

**¿Por qué hay que modificar `FECHA_inicio_FE`?**
Es un checkpoint que le dice al job "ya procesé hasta esta fecha". Si no se retrocede al día anterior a la fecha más antigua a reprocesar, el job asume que esas fechas ya fueron procesadas y las saltea.

**¿Cómo se diferencia el SHORT del LONG recovery?**
Si la fecha más antigua faltante tiene ≤ 2 días de antigüedad, el job diario puede alcanzarla con su ventana habitual (SHORT). Si tiene > 2 días, la ventana no los alcanza y hay que modificar el filtro temporalmente (LONG).
