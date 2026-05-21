-- ============================================================
-- SETUP: Tablas necesarias en Teradata para TV Recovery
-- Ejecutar una sola vez antes de la primera ejecución del script
-- ============================================================

-- 1. Tabla de log de ejecuciones del recovery
--    Registra cada estado de cada ejecución para auditoría y rollback garantizado
CREATE MULTISET TABLE AR_PROD_SANDBOX.TV_RECOVERY_LOG,
     NO FALLBACK,
     NO BEFORE JOURNAL,
     NO AFTER JOURNAL,
     CHECKSUM = DEFAULT,
     DEFAULT MERGEBLOCKRATIO
     (
      EXECUTION_ID     VARCHAR(50)   NOT NULL,
      FECHA_EJECUCION  TIMESTAMP(0)  NOT NULL DEFAULT CURRENT_TIMESTAMP,
      ESTADO           VARCHAR(50)   NOT NULL,
      FECHAS_FALTANTES VARCHAR(500),
      DETALLE          VARCHAR(2000),
      TIPO_RECOVERY    VARCHAR(20)
     )
PRIMARY INDEX (EXECUTION_ID);

-- 2. Verificar que la tabla se creó correctamente
SELECT * FROM AR_PROD_SANDBOX.TV_RECOVERY_LOG ORDER BY FECHA_EJECUCION DESC;

-- ============================================================
-- QUERIES DE MONITOREO (para usar durante operación)
-- ============================================================

-- Ver últimas ejecuciones del recovery
SELECT
    EXECUTION_ID,
    FECHA_EJECUCION,
    ESTADO,
    TIPO_RECOVERY,
    FECHAS_FALTANTES,
    DETALLE
FROM AR_PROD_SANDBOX.TV_RECOVERY_LOG
ORDER BY FECHA_EJECUCION DESC;

-- Ver ejecuciones con errores
SELECT *
FROM AR_PROD_SANDBOX.TV_RECOVERY_LOG
WHERE ESTADO IN ('ERROR_SIN_ROLLBACK', 'ERROR_CON_ROLLBACK_OK')
ORDER BY FECHA_EJECUCION DESC;

-- Ver si hay ejecuciones incompletas que requieran atención
SELECT *
FROM AR_PROD_SANDBOX.TV_RECOVERY_LOG
WHERE ESTADO IN (
    'PARAMETROS_MODIFICADOS',
    'WRK_VACIADA',
    'CHECKPOINT_ACTUALIZADO',
    'JOB_LANZADO',
    'WRK_VALIDADA',
    'CADENA_EJECUTADA'
)
ORDER BY FECHA_EJECUCION DESC;

-- ============================================================
-- QUERY MANUAL DE ROLLBACK DE EMERGENCIA
-- Usar solo si el script falla y el rollback automático no se ejecutó
-- Reemplazar los valores según el estado actual
-- ============================================================

/*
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

-- Paso 4: Restaurar FECHA_inicio_FE (reemplazar con el valor del backup)
-- Consultar primero el backup para obtener el valor original:
-- SELECT FECHA_inicio_FE FROM AR_PROD_SANDBOX.LOG_PROCESO_ULTIMA_EJECUCION_BKP_<EXECUTION_ID>
-- WHERE PROCESO_ID = 291486;
UPDATE AR_PROD_HUB_LOG.LOG_PROCESO_ULTIMA_EJECUCION
SET FECHA_inicio_FE = <VALOR_ORIGINAL>
WHERE PROCESO_ID = 291486;

-- Verificar rollback
SELECT FILTRO_ORIGEN FROM AR_PROD_HUB_DATA.PARAMETROS_TRANSFERENCIA_GENERICA WHERE Transferencia_ID = 99;
SELECT AGRUPADOR_CD FROM AR_PROD_HUB_DATA.PARAMETROS_TRANSFERENCIA_GENERICA WHERE Transferencia_ID IN (100,101,102,103,104,51,50);
SELECT FECHA_inicio_FE FROM AR_PROD_HUB_LOG.LOG_PROCESO_ULTIMA_EJECUCION WHERE PROCESO_ID = 291486;
*/
