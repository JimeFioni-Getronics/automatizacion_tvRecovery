-- ============================================================
-- 02_tables.sql
-- Crea todas las tablas necesarias para la simulación
-- de tv_recovery en PostgreSQL.
--
-- Las tablas usan la misma estructura que Teradata pero con
-- sintaxis PostgreSQL estándar (sin MULTISET, PRIMARY INDEX, etc.)
-- ============================================================

-- ============================================================
-- Schema: AR_PROD_HUB_DIM_VW
-- ============================================================

-- D_CALENDARIO: Dimensión de fechas (fecha_id en formato YYYYMMDD como integer)
-- El script Python compara fecha_id con CURRENT_DATE - N (transforma el shim)
CREATE TABLE ar_prod_hub_dim_vw.d_calendario (
    fecha_id    INTEGER     NOT NULL,
    fecha_date  DATE        NOT NULL,
    anio        SMALLINT,
    mes         SMALLINT,
    dia         SMALLINT,
    CONSTRAINT pk_d_calendario PRIMARY KEY (fecha_id)
);

-- F_TR_Consumos_TV_D: Tabla de hechos principal - la que monitorean los usuarios
-- Si alguna fecha tiene COUNT < umbral_registros → recovery
CREATE TABLE ar_prod_hub_dim_vw.f_tr_consumos_tv_d (
    fecha_inicio_consumo_tv_id  INTEGER         NOT NULL,
    id_usuario                  BIGINT,
    tipo_consumo_tv_cd          VARCHAR(20),
    duracion_consumo_nr         NUMERIC(15,2),
    canal_cd                    VARCHAR(50),
    servicio_cd                 VARCHAR(50),
    id_suscripcion              BIGINT,
    created_at                  TIMESTAMP(0)    DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_f_tr_consumos_fecha
    ON ar_prod_hub_dim_vw.f_tr_consumos_tv_d (fecha_inicio_consumo_tv_id);


-- ============================================================
-- Schema: AR_PROD_HUB_DATA
-- ============================================================

-- PARAMETROS_TRANSFERENCIA_GENERICA: Configuración de los procesos DataStage/ControlM
-- El recovery modifica FILTRO_ORIGEN del proceso 99 y AGRUPADOR_CD de 50,51,100-104
CREATE TABLE ar_prod_hub_data.parametros_transferencia_generica (
    transferencia_id    INTEGER         NOT NULL,
    agrupador_cd        VARCHAR(100)    NOT NULL,
    tabla_origen        VARCHAR(300),
    tabla_destino       VARCHAR(300),
    campos_origen       VARCHAR(2000),
    campos_destino      VARCHAR(2000),
    filtro_origen       VARCHAR(500),
    descripcion         VARCHAR(300),
    activo              CHAR(1)         DEFAULT 'S',
    CONSTRAINT pk_params_transf PRIMARY KEY (transferencia_id)
);


-- ============================================================
-- Schema: AR_PROD_HUB_LOG
-- ============================================================

-- LOG_PROCESO_ULTIMA_EJECUCION: Checkpoints de jobs
-- El recovery modifica FECHA_inicio_FE del proceso 291486 (F_TR_Consumos_TV_D)
-- Formato FECHA_inicio_FE: 1YYMMDD (ej: 2026-03-24 → 1260324)
CREATE TABLE ar_prod_hub_log.log_proceso_ultima_ejecucion (
    proceso_id          INTEGER         NOT NULL,
    fecha_inicio_fe     INTEGER,
    fecha_fin_fe        INTEGER,
    estado              VARCHAR(50),
    ultima_ejecucion    TIMESTAMP(0),
    CONSTRAINT pk_log_proceso PRIMARY KEY (proceso_id)
);


-- ============================================================
-- Schema: AR_PROD_HUB_WORK
-- ============================================================

-- GVP_CONSUMO_TV_WRK: Tabla staging del job HDP_GVP_D_QG
-- Se vacía antes del reproceso y se valida después
CREATE TABLE ar_prod_hub_work.gvp_consumo_tv_wrk (
    fecha                       INTEGER         NOT NULL,
    fecha_inicio_consumo_fh     TIMESTAMP(0),
    fecha_fin_consumo_fh        TIMESTAMP(0),
    tipo_consumo_tv_cd          VARCHAR(20),
    duracion_consumo_nr         NUMERIC(15,2),
    id_usuario                  BIGINT,
    canal_cd                    VARCHAR(50),
    servicio_cd                 VARCHAR(50),
    id_suscripcion              BIGINT,
    loaded_at                   TIMESTAMP(0)    DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_wrk_fecha ON ar_prod_hub_work.gvp_consumo_tv_wrk (fecha);


-- ============================================================
-- Schema: AR_PROD_SANDBOX
-- ============================================================

-- TV_RECOVERY_LOG: Log de ejecuciones del script de recovery
-- Creado por setup_teradata.sql en producción
CREATE TABLE ar_prod_sandbox.tv_recovery_log (
    execution_id        VARCHAR(50)     NOT NULL,
    fecha_ejecucion     TIMESTAMP(0)    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    estado              VARCHAR(50)     NOT NULL,
    fechas_faltantes    VARCHAR(500),
    detalle             VARCHAR(2000),
    tipo_recovery       VARCHAR(20)
);

CREATE INDEX idx_recovery_log_fecha
    ON ar_prod_sandbox.tv_recovery_log (fecha_ejecucion DESC);

CREATE INDEX idx_recovery_log_estado
    ON ar_prod_sandbox.tv_recovery_log (estado);


-- ============================================================
-- Vista DBC.TablesV simulada para verificar existencia de tablas
-- El shim redirige DBC.TablesV → information_schema.tables
-- Esta vista facilita la consulta con la misma sintaxis
-- ============================================================
CREATE VIEW ar_prod_sandbox.v_tables AS
SELECT
    table_schema    AS "DatabaseName",
    table_name      AS "TableName",
    table_type
FROM information_schema.tables
WHERE table_schema NOT IN ('pg_catalog', 'information_schema');
