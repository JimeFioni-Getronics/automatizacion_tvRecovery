-- ============================================================
-- init.hql
-- Inicialización de tablas Hive para el entorno de simulación tv_recovery
--
-- Crea el database 'trafico' con las 4 tablas fuente que verifica hadoop_checker.py:
--   - trafico.gvp_iptv_calicux   (consumo IPTV - Calicux)
--   - trafico.gvp_ott_youbora    (consumo OTT - Youbora)
--   - trafico.gvp_iptv_users     (usuarios IPTV)
--   - trafico.gvp_ott_users      (usuarios OTT)
--
-- Todas tienen columna 'day' (INTEGER, formato YYYYMMDD) para partición.
--
-- DATOS CARGADOS:
--   - Días D-1 a D-6 con datos (incluyendo D-5 y D-4 que faltan en Teradata)
--   - Esto hace que hadoop_checker retorne True → flujo SHORT o LONG recovery
--   - Para probar el path SFTP: borrar manualmente datos de D-5 y D-4 en estas tablas
-- ============================================================

-- Crear database de tráfico
CREATE DATABASE IF NOT EXISTS trafico
  COMMENT 'Base de datos de tráfico TV para simulación tv_recovery';

USE trafico;

-- ============================================================
-- gvp_iptv_calicux: Consumo IPTV (fuente principal del proceso 99)
-- ============================================================
CREATE TABLE IF NOT EXISTS trafico.gvp_iptv_calicux (
    day         INT         COMMENT 'Fecha en formato YYYYMMDD',
    id_usuario  STRING      COMMENT 'Identificador de usuario',
    tipo        STRING      COMMENT 'Tipo de consumo: LIVE, VOD, ATV',
    duracion    DOUBLE      COMMENT 'Duración en segundos',
    canal       STRING      COMMENT 'Código de canal',
    servicio    STRING      COMMENT 'Servicio: IPTV'
)
STORED AS ORC
TBLPROPERTIES ('transactional'='false');

-- ============================================================
-- gvp_ott_youbora: Consumo OTT (proceso 142)
-- ============================================================
CREATE TABLE IF NOT EXISTS trafico.gvp_ott_youbora (
    day         INT         COMMENT 'Fecha en formato YYYYMMDD',
    id_usuario  STRING      COMMENT 'Identificador de usuario',
    tipo        STRING      COMMENT 'Tipo de consumo: LIVE, VOD',
    duracion    DOUBLE      COMMENT 'Duración en segundos',
    plataforma  STRING      COMMENT 'Plataforma OTT',
    servicio    STRING      COMMENT 'Servicio: OTT'
)
STORED AS ORC
TBLPROPERTIES ('transactional'='false');

-- ============================================================
-- gvp_iptv_users: Usuarios IPTV
-- ============================================================
CREATE TABLE IF NOT EXISTS trafico.gvp_iptv_users (
    day         INT         COMMENT 'Fecha en formato YYYYMMDD',
    id_usuario  STRING      COMMENT 'Identificador de usuario',
    nombre      STRING      COMMENT 'Nombre del usuario (anonimizado)',
    tipo_cuenta STRING      COMMENT 'Tipo de cuenta'
)
STORED AS ORC
TBLPROPERTIES ('transactional'='false');

-- ============================================================
-- gvp_ott_users: Usuarios OTT
-- ============================================================
CREATE TABLE IF NOT EXISTS trafico.gvp_ott_users (
    day         INT         COMMENT 'Fecha en formato YYYYMMDD',
    id_usuario  STRING      COMMENT 'Identificador de usuario',
    nombre      STRING      COMMENT 'Nombre del usuario (anonimizado)',
    plataforma  STRING      COMMENT 'Plataforma OTT'
)
STORED AS ORC
TBLPROPERTIES ('transactional'='false');


-- ============================================================
-- CARGA DE DATOS DE PRUEBA
-- Inserta registros para D-1 hasta D-6 (inclusive D-5 y D-4 = "fechas faltantes")
-- Esto permite que hadoop_checker.verificar_fechas_disponibles retorne True
-- y el recovery avance al flujo LONG RECOVERY.
-- ============================================================

-- gvp_iptv_calicux: 10 registros por fecha (D-1 a D-6)
INSERT INTO trafico.gvp_iptv_calicux
SELECT
    CAST(date_format(date_sub(current_date(), offset_days), 'yyyyMMdd') AS INT) AS day,
    CONCAT('IPTV_USER_', CAST(seq AS STRING))                                   AS id_usuario,
    CASE (seq % 3)
        WHEN 0 THEN 'LIVE'
        WHEN 1 THEN 'VOD'
        ELSE        'ATV'
    END                                                                          AS tipo,
    CAST(1800 + (seq * 120) AS DOUBLE)                                          AS duracion,
    CONCAT('CANAL_', CAST((seq % 20 + 1) AS STRING))                           AS canal,
    'IPTV'                                                                       AS servicio
FROM (
    SELECT 1 AS offset_days, seq FROM (
        SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4
        UNION ALL SELECT 5 UNION ALL SELECT 6 UNION ALL SELECT 7 UNION ALL SELECT 8
        UNION ALL SELECT 9 UNION ALL SELECT 10
    ) s
    UNION ALL
    SELECT 2, seq FROM (
        SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4
        UNION ALL SELECT 5 UNION ALL SELECT 6 UNION ALL SELECT 7 UNION ALL SELECT 8
        UNION ALL SELECT 9 UNION ALL SELECT 10
    ) s
    UNION ALL
    SELECT 3, seq FROM (
        SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4
        UNION ALL SELECT 5 UNION ALL SELECT 6 UNION ALL SELECT 7 UNION ALL SELECT 8
        UNION ALL SELECT 9 UNION ALL SELECT 10
    ) s
    UNION ALL
    -- D-4: fecha faltante en Teradata — Hive SÍ tiene datos → LONG RECOVERY
    SELECT 4, seq FROM (
        SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4
        UNION ALL SELECT 5 UNION ALL SELECT 6 UNION ALL SELECT 7 UNION ALL SELECT 8
        UNION ALL SELECT 9 UNION ALL SELECT 10
    ) s
    UNION ALL
    -- D-5: fecha faltante en Teradata — Hive SÍ tiene datos → LONG RECOVERY
    SELECT 5, seq FROM (
        SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4
        UNION ALL SELECT 5 UNION ALL SELECT 6 UNION ALL SELECT 7 UNION ALL SELECT 8
        UNION ALL SELECT 9 UNION ALL SELECT 10
    ) s
    UNION ALL
    SELECT 6, seq FROM (
        SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4
        UNION ALL SELECT 5 UNION ALL SELECT 6 UNION ALL SELECT 7 UNION ALL SELECT 8
        UNION ALL SELECT 9 UNION ALL SELECT 10
    ) s
) dates_seqs;

-- gvp_ott_youbora: misma estructura
INSERT INTO trafico.gvp_ott_youbora
SELECT
    CAST(date_format(date_sub(current_date(), offset_days), 'yyyyMMdd') AS INT) AS day,
    CONCAT('OTT_USER_', CAST(seq AS STRING))                                    AS id_usuario,
    CASE (seq % 2) WHEN 0 THEN 'LIVE' ELSE 'VOD' END                           AS tipo,
    CAST(900 + (seq * 60) AS DOUBLE)                                            AS duracion,
    CONCAT('OTT_PLATFORM_', CAST((seq % 3 + 1) AS STRING))                    AS plataforma,
    'OTT'                                                                        AS servicio
FROM (
    SELECT 1 AS offset_days, seq FROM (SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4 UNION ALL SELECT 5) s
    UNION ALL SELECT 2, seq FROM (SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4 UNION ALL SELECT 5) s
    UNION ALL SELECT 3, seq FROM (SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4 UNION ALL SELECT 5) s
    UNION ALL SELECT 4, seq FROM (SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4 UNION ALL SELECT 5) s
    UNION ALL SELECT 5, seq FROM (SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4 UNION ALL SELECT 5) s
    UNION ALL SELECT 6, seq FROM (SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4 UNION ALL SELECT 5) s
) ds;

-- gvp_iptv_users
INSERT INTO trafico.gvp_iptv_users
SELECT
    CAST(date_format(date_sub(current_date(), offset_days), 'yyyyMMdd') AS INT) AS day,
    CONCAT('IPTV_USER_', CAST(seq AS STRING))                                   AS id_usuario,
    CONCAT('Usuario_', CAST(seq AS STRING))                                     AS nombre,
    CASE (seq % 2) WHEN 0 THEN 'PREMIUM' ELSE 'BASICO' END                     AS tipo_cuenta
FROM (
    SELECT 1 AS offset_days, seq FROM (SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3) s
    UNION ALL SELECT 2, seq FROM (SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3) s
    UNION ALL SELECT 3, seq FROM (SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3) s
    UNION ALL SELECT 4, seq FROM (SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3) s
    UNION ALL SELECT 5, seq FROM (SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3) s
    UNION ALL SELECT 6, seq FROM (SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3) s
) ds;

-- gvp_ott_users
INSERT INTO trafico.gvp_ott_users
SELECT
    CAST(date_format(date_sub(current_date(), offset_days), 'yyyyMMdd') AS INT) AS day,
    CONCAT('OTT_USER_', CAST(seq AS STRING))                                    AS id_usuario,
    CONCAT('OttUser_', CAST(seq AS STRING))                                     AS nombre,
    CASE (seq % 3) WHEN 0 THEN 'FLOW' WHEN 1 THEN 'STARPLUS' ELSE 'HBO' END   AS plataforma
FROM (
    SELECT 1 AS offset_days, seq FROM (SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3) s
    UNION ALL SELECT 2, seq FROM (SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3) s
    UNION ALL SELECT 3, seq FROM (SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3) s
    UNION ALL SELECT 4, seq FROM (SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3) s
    UNION ALL SELECT 5, seq FROM (SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3) s
    UNION ALL SELECT 6, seq FROM (SELECT 1 AS seq UNION ALL SELECT 2 UNION ALL SELECT 3) s
) ds;


-- Verificar que los datos se cargaron correctamente
SELECT 'gvp_iptv_calicux' AS tabla, day, COUNT(*) AS total
FROM trafico.gvp_iptv_calicux
GROUP BY day ORDER BY day;
