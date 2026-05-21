# 02 — Arquitectura del proyecto

## Principios de diseño

**Separación de responsabilidades:** Cada módulo tiene una única responsabilidad. `teradata_ops.py` es el único que escribe SQL. `notifier.py` es el único que envía mails. Esto facilita el testing y el mantenimiento.

**Configuración centralizada:** Todo parámetro configurable vive en `config.yaml`. Ningún módulo tiene valores hardcodeados. Esto permite cambiar credenciales, umbrales o IDs sin tocar el código.

**Estado persistente dual:** El estado del proceso se escribe en Teradata Y en un archivo JSON local simultáneamente. Si Teradata falla, el JSON garantiza que se pueda detectar una ejecución previa incompleta. Si el sistema de archivos falla, Teradata lo cubre.

**Rollback garantizado:** Cualquier excepción en `long_recovery.py` es capturada. El bloque `except` siempre ejecuta el rollback antes de notificar. Los parámetros de Teradata nunca quedan en estado inconsistente por una falla del script.

**Modo mock para ControlM:** Como la API de ControlM no está documentada, el cliente tiene un modo mock que simula las llamadas. Al activar el modo real, solo cambia la implementación interna; la interfaz que usa `long_recovery.py` no cambia.

---

## Flujo de ejecución completo

```
main.py
  │
  ├── Cargar config.yaml
  ├── Conectar Teradata
  ├── Inicializar StateManager
  │
  ├── [Verificar ejecución previa incompleta]
  │   └── Si existe → rollback → marcar como resuelta
  │
  ├── Detector.detectar_fechas_faltantes()
  │   └── Si no hay faltantes → EXIT OK
  │
  ├── HadoopChecker.todas_las_fechas_disponibles()
  │   └── Si NO están en Hadoop:
  │       ├── SFTPHandler.obtener_archivos_faltantes()
  │       │   └── Si no están en SFTP → notificar → EXIT
  │       └── SFTPHandler.descargar() + HiveLoader.cargar()
  │
  └── Si están en Hadoop (o se cargaron desde SFTP):
      ├── tipo == SHORT → ShortRecovery.ejecutar()
      └── tipo == LONG  → LongRecovery.ejecutar()
```

### Flujo interno de LongRecovery

```
LongRecovery.ejecutar()
  │
  ├── StateManager.inicializar()              → estado: INICIADO
  ├── Notifier.notificar_inicio()
  │
  ├── _paso_backup()
  │   ├── TeradataOps.crear_backup_parametros()
  │   ├── TeradataOps.crear_backup_log_ejecucion()
  │   ├── TeradataOps.obtener_fecha_inicio_fe_actual()  ← guardar para rollback
  │   └── StateManager.avanzar(BACKUP_OK)
  │
  ├── _paso_modificar_parametros()
  │   ├── TeradataOps.actualizar_filtro_origen()
  │   ├── TeradataOps.holdear_procesos()
  │   ├── TeradataOps.validar_parametros_modificados()
  │   └── StateManager.avanzar(PARAMETROS_MODIFICADOS)   ← desde acá: rollback ante falla
  │
  ├── _paso_vaciar_wrk()
  │   ├── TeradataOps.vaciar_wrk()
  │   └── StateManager.avanzar(WRK_VACIADA)
  │
  ├── _paso_actualizar_checkpoint()
  │   ├── TeradataOps.actualizar_fecha_inicio_fe()
  │   └── StateManager.avanzar(CHECKPOINT_ACTUALIZADO)
  │
  ├── _paso_lanzar_job()
  │   ├── ControlMClient.lanzar_job()
  │   ├── StateManager.avanzar(JOB_LANZADO)
  │   ├── ControlMClient.monitorear_job()
  │   ├── TeradataOps.validar_wrk()
  │   └── StateManager.avanzar(WRK_VALIDADA)
  │
  ├── _paso_ejecutar_cadena()
  │   ├── [Para cada job en cadena_jobs]:
  │   │   └── ControlMClient.lanzar_job_cadena()
  │   └── StateManager.avanzar(CADENA_EJECUTADA)
  │
  ├── _paso_rollback()
  │   ├── TeradataOps.ejecutar_rollback_completo()
  │   └── StateManager.avanzar(ROLLBACK_OK)
  │
  └── _paso_finalizar()
      ├── StateManager.avanzar(FINALIZADO)
      ├── StateManager.limpiar_json()
      └── Notifier.notificar_finalizacion()

  [Si cualquier paso lanza excepción]:
  └── _manejar_error()
      ├── TeradataOps.ejecutar_rollback_completo()
      ├── StateManager.avanzar(ERROR_CON_ROLLBACK_OK | ERROR_SIN_ROLLBACK)
      └── Notifier.notificar_error()
```

---

## Dependencias entre módulos

```
main.py
  ├── modules/detector.py          (depende de: td_conn, config)
  ├── modules/hadoop_checker.py    (depende de: hive_conn, config)
  ├── modules/sftp_handler.py      (depende de: config)
  ├── modules/hive_loader.py       (depende de: hive_conn, config)
  ├── modules/teradata_ops.py      (depende de: td_conn, config)
  ├── modules/state_manager.py     (depende de: td_conn, config)
  ├── modules/notifier.py          (depende de: config)
  ├── modules/controlm_client.py   (depende de: config)
  ├── recovery/short_recovery.py   (depende de: controlm_client, state_manager, notifier, config)
  └── recovery/long_recovery.py    (depende de: teradata_ops, controlm_client, state_manager, notifier, config)
```

Ningún módulo de `modules/` importa a otro módulo de `modules/`. Solo `recovery/` importa de `modules/`. Esto evita dependencias circulares y facilita el testing aislado.

---

## Tabla de estados del StateManager

| Estado | Significado | ¿Requiere rollback si se interrumpe? |
|--------|-------------|--------------------------------------|
| INICIADO | Recovery comenzó | No |
| BACKUP_OK | Backups creados en sandbox | No |
| PARAMETROS_MODIFICADOS | Teradata fue modificado | **SÍ** |
| WRK_VACIADA | WRK vaciada | **SÍ** |
| CHECKPOINT_ACTUALIZADO | FECHA_inicio_FE modificado | **SÍ** |
| JOB_LANZADO | Job corriendo en ControlM | **SÍ** |
| WRK_VALIDADA | WRK tiene los datos correctos | **SÍ** |
| CADENA_EJECUTADA | Jobs de cadena ejecutados | **SÍ** |
| ROLLBACK_OK | Parámetros restaurados | No |
| FINALIZADO | Proceso completo | No |
| ERROR_CON_ROLLBACK_OK | Error pero sistema limpio | No |
| ERROR_SIN_ROLLBACK | Error crítico, sistema inconsistente | N/A (ya falló) |

---

## Decisiones de diseño documentadas

**¿Por qué no se crearon procesos 99_recovery, 142_recovery, 143_recovery en DataStage?**
Se evaluó esta alternativa pero se descartó porque: (a) los procesos de DataStage hacen más que solo la query visible (manejo de tipos, generación de ID_SUBROGADO, logging); (b) replicar esa lógica en Python introduce riesgo de inconsistencias silenciosas; (c) automatizar la WA existente es más seguro porque esa lógica ya está probada en producción.

**¿Por qué el estado se guarda en Teradata Y en JSON?**
Si Teradata falla durante el proceso (un escenario posible dado que es también el sistema que estamos modificando), el archivo JSON garantiza que al reiniciar se detecte la ejecución incompleta. El JSON es el fallback de last resort.

**¿Por qué el ControlM client tiene modo mock?**
La API de ControlM no estaba documentada al momento de desarrollo. El modo mock permite desarrollar, testear y hacer demos del flujo completo sin depender de ControlM. El diseño de interfaz pública estable (`lanzar_job`, `monitorear_job`, `lanzar_job_cadena`) garantiza que al implementar el modo real, el resto del código no cambia.

**¿Por qué el rollback vacía la WRK?**
La WRK es una tabla de staging compartida. Si se deja con datos del reproceso, el job diario siguiente puede comportarse de forma inesperada (duplicar datos o saltearse fechas). Vaciarla garantiza que el job diario parte siempre de un estado limpio.
