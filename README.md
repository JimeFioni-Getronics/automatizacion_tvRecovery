# Automatización TV Recovery — Hadoop / Teradata

Automatización del reproceso de la tabla `F_TR_Consumos_TV_D` en Teradata cuando detecta fechas con datos insuficientes de consumo de televisión.

Reemplaza un proceso manual de 5 pasos que el equipo de operaciones ejecutaba ante cada falla, con alto riesgo de dejar el sistema en estado inconsistente si el rollback se realizaba incorrectamente.

---

## Estructura del repositorio

```
/
├── tv_recovery/          Código Python del proceso de automatización
├── servicios/            Entorno de simulación local (Docker)
├── Reproceso F_TR_Consumos_TV_D.pdf   Documento original del proceso manual
└── README.md             Este archivo
```

---

## El problema que resuelve

La tabla `AR_PROD_HUB_DIM_VW.F_TR_Consumos_TV_D` registra el consumo diario de TV (IPTV y OTT) de todos los usuarios. Periódicamente, algunas fechas quedan con menos de **6 millones de registros** porque el job de carga `HDP_GVP_D_QG` tiene una ventana de solo D-1: si Hadoop recibió los archivos con más de un día de retraso, esas fechas quedan vacías en Teradata indefinidamente.

El script detecta este problema automáticamente a las **07:00** y lo resuelve sin intervención humana.

---

## Pipeline de datos

```
SFTP (10.25.205.59)
  ↓  cadena previa en ControlM
Hadoop / Hive  (trafico.gvp_iptv_calicux, gvp_ott_youbora, ...)
  ↓  job HDP_GVP_D_QG
Teradata WRK  (AR_PROD_HUB_WORK.GVP_CONSUMO_TV_WRK)
  ↓  cadena DW-HUB_EDW_CONSUMOS_TELEVISION
Teradata final  (AR_PROD_HUB_DIM_VW.F_TR_Consumos_TV_D)  ← tabla que consulta el negocio
```

---

## Lógica de recuperación

El script implementa dos flujos según la antigüedad del problema:

| Situación | Recovery |
|-----------|----------|
| Datos faltantes de hace ≤ 2 días | **SHORT:** relanza el job directamente |
| Datos faltantes de hace > 2 días | **LONG:** modifica parámetros en Teradata, relanza el job y ejecuta rollback garantizado al finalizar |
| Datos no están en Hadoop pero sí en SFTP | Descarga y carga en Hive, luego continúa con SHORT o LONG |
| Datos no están ni en Hadoop ni en SFTP | Envía mail de alerta y solicita intervención manual |

El rollback de parámetros de Teradata es **siempre garantizado**, incluso ante interrupciones del proceso.

---

## Módulos principales (`tv_recovery/`)

| Módulo | Responsabilidad |
|--------|----------------|
| `main.py` | Orquestador — árbol de decisión completo |
| `modules/detector.py` | Detecta fechas con < umbral de registros |
| `modules/hadoop_checker.py` | Verifica disponibilidad en Hive |
| `modules/sftp_handler.py` | Busca y descarga archivos del SFTP |
| `modules/hive_loader.py` | Carga archivos en Hive |
| `modules/controlm_client.py` | Interacción con ControlM (modo mock y real) |
| `modules/teradata_ops.py` | Todas las operaciones SQL sobre Teradata |
| `modules/state_manager.py` | Estado persistente dual (Teradata + JSON local) |
| `modules/notifier.py` | Notificaciones por mail HTML |
| `recovery/short_recovery.py` | Flujo para demoras ≤ 2 días |
| `recovery/long_recovery.py` | Flujo completo con rollback garantizado |

---

## Entorno de simulación local (`servicios/`)

Simula todos los sistemas externos con Docker. No se necesita acceso a producción para desarrollar.

| Servicio | Imagen | Puerto |
|----------|--------|--------|
| Teradata (simulado) | `postgres:16` | 5432 |
| Hadoop / Hive | `apache/hive:4.0.0` | 10000 |
| SFTP | `atmoz/sftp` | 2222 |
| ControlM mock | Flask custom | 8443 |
| MailHog (mails) | `mailhog/mailhog` | 8025 |

### Inicio rápido

```bash
# 1. Levantar los servicios
cd servicios
docker-compose up -d

# 2. Instalar el shim de Teradata → PostgreSQL
copy servicios\teradatasql_shim\teradatasql.py tv_recovery\teradatasql.py

# 3. Activar la configuración de pruebas
copy tv_recovery\config\config_test.yaml tv_recovery\config\config.yaml

# 4. Instalar dependencias
cd tv_recovery
pip install -r requirements.txt
pip install psycopg2-binary

# 5. Ejecutar
python main.py
```

Ver mails generados en **http://localhost:8025**

---

## Estado del proyecto

### Completo ✅
- Lógica de detección y árbol de decisión
- Short recovery y long recovery con rollback garantizado
- Manejo de estado con persistencia dual (Teradata + JSON)
- Notificaciones por mail en todos los escenarios
- ControlM en modo mock
- Entorno de simulación Docker completo
- Tests unitarios parciales

### Pendiente ⏳
- **Integración real con API de ControlM** — bloqueante para producción (esperando documentación del equipo de DataStage)
- Confirmar convención de nombres de archivos SFTP con área técnica
- Completar suite de tests unitarios
- Deploy en Rundeck (schedule `0 0 7 * * ?`)

---

## Documentación

| Documento | Contenido |
|-----------|-----------|
| [`tv_recovery/guia_usuario.md`](tv_recovery/guia_usuario.md) | Guía completa para continuar el desarrollo |
| [`tv_recovery/README.md`](tv_recovery/README.md) | Documentación técnica detallada de cada módulo |
| [`tv_recovery/context/`](tv_recovery/context/) | Contexto de negocio, arquitectura, modelo de datos y trabajo pendiente |
| [`tv_recovery/CLAUDE.md`](tv_recovery/CLAUDE.md) | Instrucciones para agentes Claude Code |
| [`servicios/README.md`](servicios/README.md) | Instrucciones del entorno de simulación Docker |
| [`servicios/CREDENCIALES.md`](servicios/CREDENCIALES.md) | Credenciales del entorno de pruebas |
| `Reproceso F_TR_Consumos_TV_D.pdf` | Documento original del proceso manual (referencia) |
