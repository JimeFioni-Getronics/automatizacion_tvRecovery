# CLAUDE.md — Contexto para Claude Code

Este archivo le dice a Claude Code todo lo que necesita saber para trabajar en este proyecto sin perder contexto entre sesiones.

---

## ¿Qué es este proyecto?

Un script Python que automatiza el reproceso de la tabla `F_TR_Consumos_TV_D` en Teradata cuando detecta fechas con menos de 6 millones de registros. Reemplaza un proceso manual que hacía el equipo de operaciones.

El proyecto está completamente diseñado y codificado. La mayor parte del trabajo futuro es:
1. Integrar la API real de ControlM (hoy está en modo mock)
2. Escribir tests unitarios
3. Ajustar detalles de configuración al conectar con los sistemas reales

---

## Archivos de contexto disponibles

Antes de trabajar en cualquier tarea, leer en este orden:

```
CLAUDE.md                          ← este archivo (leer primero siempre)
context/01_business_context.md     ← qué problema resuelve y por qué
context/02_architecture.md         ← cómo está estructurado el código
context/03_data_model.md           ← tablas de Teradata y Hadoop involucradas
context/04_pending_work.md         ← qué falta hacer y decisiones pendientes
```

---

## Reglas de trabajo en este proyecto

### Lo que NO hay que cambiar sin consultar
- La lógica del árbol de decisión en `main.py` (fue validada con el equipo de negocio)
- El orden de los pasos del rollback en `teradata_ops.py` (tiene dependencias de negocio)
- Los IDs de procesos en `config.yaml` (valores de producción: 99, 142, 143 para recovery; 50, 51, 100-104 para holdear)
- El formato de fecha `1YYMMDD` de `FECHA_inicio_FE` (formato propietario del sistema)

### Convenciones del proyecto
- Toda query SQL vive en `teradata_ops.py`. Ningún otro módulo escribe SQL directamente.
- Toda comunicación por mail pasa por `notifier.py`. Ningún otro módulo envía mails.
- El estado del proceso se escribe SIEMPRE en dos lugares: Teradata + JSON local.
- Cada módulo recibe `config: dict` como parámetro. Nunca lee `config.yaml` directamente.
- Los logs usan `logging.getLogger(__name__)` en cada módulo.

### Al modificar `controlm_client.py`
- Respetar la interfaz pública: `lanzar_job()`, `monitorear_job()`, `lanzar_job_cadena()`
- Implementar solo los métodos marcados con `TODO` en la sección "IMPLEMENTACIÓN REAL"
- No tocar los métodos mock ni el modo de selección entre mock y real
- El retry ante error 9134 debe estar en `_monitorear_job_real()`, no en `long_recovery.py`

### Al escribir tests
- Mockear siempre las conexiones a Teradata, Hive, SFTP y ControlM
- Los tests de `detector.py` deben verificar el cálculo de `FECHA_inicio_FE` con casos borde (fin de mes, fin de año)
- Los tests de `long_recovery.py` deben verificar que el rollback se ejecuta incluso cuando el paso de cadena falla
- Ver `context/04_pending_work.md` para la lista completa de tests pendientes

---

## Estado actual del proyecto

### Completado ✅
- Árbol de decisión completo (`main.py`)
- Detección de fechas faltantes (`detector.py`)
- Verificación en Hadoop (`hadoop_checker.py`)
- Manejo de SFTP (`sftp_handler.py`)
- Carga en Hive (`hive_loader.py`)
- Todas las operaciones SQL de Teradata (`teradata_ops.py`)
- Manejo de estado con doble persistencia (`state_manager.py`)
- Notificaciones por mail (`notifier.py`)
- Short recovery (`short_recovery.py`)
- Long recovery con rollback garantizado (`long_recovery.py`)
- ControlM en modo mock (`controlm_client.py`)
- Setup SQL (`setup_teradata.sql`)
- Documentación (`README.md`)

### Pendiente ⏳
- Implementación real de la API de ControlM (esperando documentación)
- Tests unitarios de todos los módulos
- Ajuste de `hive_loader._determinar_tabla_destino()` según nombres reales de archivos SFTP
- Ajuste de `sftp_handler.buscar_archivos_por_fechas()` según convención real de nombres
- Validar accesos: SFTP programático, Hive, API ControlM
- Deploy en Rundeck

---

## Comandos útiles

```bash
# Instalar dependencias
pip install -r requirements.txt

# Ejecutar el script
python main.py

# Ver logs de la última ejecución
ls -lt logs/ | head -5
cat logs/<ultimo_log>.log
```

---

## Contexto de negocio resumido

- **Sistema origen:** Archivos depositados diariamente en SFTP → cargados en Hadoop → transferidos a Teradata por el job `HDP_GVP_D_QG`
- **Problema:** El job tiene ventana de solo D-1. Si Hadoop se atrasó, las fechas quedan vacías.
- **Umbral de alerta:** < 6,000,000 registros por fecha en `F_TR_Consumos_TV_D`
- **Ventana crítica:** El reproceso debe completarse antes de las 12:00 del día
- **Scheduler:** Rundeck, ejecución a las 07:00 diariamente
- **Interlocutores clave:** Gladys Weber (reportó el incidente original), equipo de DataStage (pendiente API de ControlM)
