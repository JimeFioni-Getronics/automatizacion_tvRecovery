-- ============================================================
-- 03_seed.sql
-- Datos semilla para simular el escenario de LONG RECOVERY
--
-- ESCENARIO SIMULADO:
--   - F_TR_Consumos_TV_D tiene 200 registros por fecha (umbral de prueba: 100)
--   - Las fechas CURRENT_DATE-5 y CURRENT_DATE-4 tienen 0 registros → faltantes
--   - CURRENT_DATE-5 tiene más de 2 días de antigüedad → LONG RECOVERY
--   - Hive TIENE datos para esas fechas → recovery avanza sin SFTP
--
-- Para simular SHORT RECOVERY: borrar los registros de CURRENT_DATE-2 solamente.
-- Para simular path SFTP: borrar datos de Hive para las fechas faltantes.
-- ============================================================

-- ============================================================
-- D_CALENDARIO: últimos 30 días
-- ============================================================
INSERT INTO ar_prod_hub_dim_vw.d_calendario (fecha_id, fecha_date, anio, mes, dia)
SELECT
    (EXTRACT(YEAR  FROM d)::INT * 10000 +
     EXTRACT(MONTH FROM d)::INT * 100   +
     EXTRACT(DAY   FROM d)::INT)            AS fecha_id,
    d                                       AS fecha_date,
    EXTRACT(YEAR  FROM d)::SMALLINT         AS anio,
    EXTRACT(MONTH FROM d)::SMALLINT         AS mes,
    EXTRACT(DAY   FROM d)::SMALLINT         AS dia
FROM generate_series(
    CURRENT_DATE - INTERVAL '29 days',
    CURRENT_DATE,
    '1 day'::INTERVAL
) AS d;


-- ============================================================
-- F_TR_Consumos_TV_D: 200 registros por fecha "OK", 0 para las faltantes
--
-- Fechas faltantes: CURRENT_DATE-5 y CURRENT_DATE-4
--   → ambas tienen > 2 días → LONG RECOVERY
--
-- Umbral en config_test.yaml: 100 (en producción es 6.000.000)
-- ============================================================
INSERT INTO ar_prod_hub_dim_vw.f_tr_consumos_tv_d
    (fecha_inicio_consumo_tv_id, id_usuario, tipo_consumo_tv_cd,
     duracion_consumo_nr, canal_cd, servicio_cd)
SELECT
    (EXTRACT(YEAR  FROM d)::INT * 10000 +
     EXTRACT(MONTH FROM d)::INT * 100   +
     EXTRACT(DAY   FROM d)::INT)                        AS fecha_inicio_consumo_tv_id,
    (1000 + s.num)                                      AS id_usuario,
    (ARRAY['LIVE','VOD','ATV'])[ 1 + (s.num % 3) ]     AS tipo_consumo_tv_cd,
    ROUND((RANDOM() * 7200)::NUMERIC, 2)                AS duracion_consumo_nr,
    'CANAL_' || (1 + (s.num % 20))                      AS canal_cd,
    'IPTV'                                              AS servicio_cd
FROM
    generate_series(
        CURRENT_DATE - INTERVAL '28 days',
        CURRENT_DATE - INTERVAL '1 day',
        '1 day'::INTERVAL
    ) AS d,
    generate_series(1, 200) AS s(num)  -- 200 filas por fecha (> umbral 100)
WHERE
    -- Omitir las fechas "faltantes" para disparar el recovery
    d NOT IN (
        CURRENT_DATE - INTERVAL '5 days',
        CURRENT_DATE - INTERVAL '4 days'
    );


-- ============================================================
-- PARAMETROS_TRANSFERENCIA_GENERICA:
-- Procesos del recovery (99, 142, 143) y procesos a holdear (50, 51, 100-104)
-- ============================================================
INSERT INTO ar_prod_hub_data.parametros_transferencia_generica
    (transferencia_id, agrupador_cd, tabla_origen, tabla_destino,
     campos_origen, campos_destino, filtro_origen, descripcion)
VALUES
-- Proceso principal de consumo TV (el que modifica el recovery con fechas específicas)
(99,  'HDP_GVP_D_QG',
    'trafico.gvp_iptv_calicux',
    'AR_PROD_HUB_WORK.GVP_CONSUMO_TV_WRK',
    'fecha,id_usuario,tipo,duracion,canal,servicio',
    'fecha,id_usuario,tipo_consumo_tv_cd,duracion_consumo_nr,canal_cd,servicio_cd',
    'And Fecha between (Current_Date - 2) / 1 + 19000000 AND (Current_Date - 1) / 1 + 19000000',
    'Consumo IPTV Calicux - ventana diaria D-2 a D-1'),

-- Proceso OTT Youbora
(142, 'HDP_GVP_D_QG',
    'trafico.gvp_ott_youbora',
    'AR_PROD_HUB_WORK.GVP_CONSUMO_TV_WRK',
    'fecha,id_usuario,tipo,duracion',
    'fecha,id_usuario,tipo_consumo_tv_cd,duracion_consumo_nr',
    'And fecha >= cast((CURRENT_DATE - 10) as int) + 19000000',
    'Consumo OTT Youbora - últimos 10 días'),

-- Proceso IPTV adicional
(143, 'HDP_GVP_D_QG',
    'trafico.gvp_iptv_calicux',
    'AR_PROD_HUB_WORK.GVP_CONSUMO_TV_WRK',
    'fecha,id_usuario',
    'fecha,id_usuario',
    'And fecha >= cast((CURRENT_DATE - 10) as int) + 19000000',
    'Consumo IPTV adicional - últimos 10 días'),

-- Procesos que se HOLDEAN durante el reproceso (AGRUPADOR_CD → HDP_GVP_D_QG_HOLD)
(50,  'HDP_GVP_D_QG',
    'trafico.gvp_iptv_calicux', 'AR_PROD_HUB_WORK.F_TR_GVP_IPTV_LOGIN_WRK',
    'fecha,id_usuario', 'fecha,id_usuario', '',
    'Login IPTV → WRK'),

(51,  'HDP_GVP_D_QG',
    'trafico.gvp_ott_youbora', 'AR_PROD_HUB_WORK.F_TR_GVP_OTT_LOGIN_WRK',
    'fecha,id_usuario', 'fecha,id_usuario', '',
    'Login OTT → WRK'),

(100, 'HDP_GVP_D_QG',
    'trafico.gvp_channels', 'AR_PROD_HUB_WORK.GVP_CHANNELS_WRK',
    'id_canal,nombre', 'canal_cd,nombre', '',
    'Catálogo canales → WRK'),

(101, 'HDP_GVP_D_QG',
    'trafico.gvp_common_epgfile', 'AR_PROD_HUB_WORK.GVP_COMMON_EPGFILE_TV_WRK',
    'id_epg,titulo', 'id_epg,titulo', '',
    'EPG → WRK'),

(102, 'HDP_GVP_D_QG',
    'trafico.gvp_contentcategories', 'AR_PROD_HUB_WORK.GVP_CONTENTCATEGORIES_WRK',
    'id_cat,nombre', 'id_cat,nombre', '',
    'Categorías contenido → WRK'),

(103, 'HDP_GVP_D_QG',
    'trafico.gvp_common_devicestype', 'AR_PROD_HUB_WORK.GVP_DEVICETYPE_WRK',
    'id_dev,tipo', 'id_dev,tipo', '',
    'Tipos de dispositivo → WRK'),

(104, 'HDP_GVP_D_QG',
    'trafico.gvp_movies', 'AR_PROD_HUB_WORK.GVP_MOVIES_WRK',
    'id_movie,titulo', 'id_movie,titulo', '',
    'Catálogo películas → WRK');


-- ============================================================
-- LOG_PROCESO_ULTIMA_EJECUCION:
-- Checkpoint del job F_TR_Consumos_TV_D (PROCESO_ID = 291486)
--
-- FECHA_inicio_FE en formato 1YYMMDD:
--   1 + ultimos2digitos(año) + mes(2dig) + dia(2dig)
--   Ej: 2026-03-24 → 1260324
-- ============================================================
INSERT INTO ar_prod_hub_log.log_proceso_ultima_ejecucion
    (proceso_id, fecha_inicio_fe, fecha_fin_fe, estado, ultima_ejecucion)
VALUES (
    291486,
    -- FECHA_inicio_FE = ayer en formato 1YYMMDD
    (1000000
     + ((EXTRACT(YEAR  FROM CURRENT_DATE - 1)::INT % 100) * 10000)
     + ( EXTRACT(MONTH FROM CURRENT_DATE - 1)::INT * 100)
     +   EXTRACT(DAY   FROM CURRENT_DATE - 1)::INT
    )::INTEGER,
    -- FECHA_fin_FE = hoy en formato 1YYMMDD
    (1000000
     + ((EXTRACT(YEAR  FROM CURRENT_DATE)::INT % 100) * 10000)
     + ( EXTRACT(MONTH FROM CURRENT_DATE)::INT * 100)
     +   EXTRACT(DAY   FROM CURRENT_DATE)::INT
    )::INTEGER,
    'COMPLETED',
    CURRENT_TIMESTAMP - INTERVAL '1 day'
);


-- ============================================================
-- Verificaciones de integridad de datos (imprime resultados en logs del container)
-- ============================================================
DO $$
DECLARE
    cnt_fechas INTEGER;
    cnt_datos  INTEGER;
    cnt_params INTEGER;
BEGIN
    SELECT COUNT(*) INTO cnt_fechas FROM ar_prod_hub_dim_vw.d_calendario;
    SELECT COUNT(DISTINCT fecha_inicio_consumo_tv_id)
           INTO cnt_datos  FROM ar_prod_hub_dim_vw.f_tr_consumos_tv_d;
    SELECT COUNT(*) INTO cnt_params FROM ar_prod_hub_data.parametros_transferencia_generica;

    RAISE NOTICE '=== SEED DATA VERIFICACIÓN ===';
    RAISE NOTICE 'D_CALENDARIO: % fechas cargadas', cnt_fechas;
    RAISE NOTICE 'F_TR_Consumos_TV_D: % fechas con datos (faltan 2 → LONG RECOVERY)', cnt_datos;
    RAISE NOTICE 'PARAMETROS_TRANSFERENCIA_GENERICA: % procesos', cnt_params;
    RAISE NOTICE 'Fechas faltantes (triggers): CURRENT_DATE-5 y CURRENT_DATE-4';
    RAISE NOTICE '==============================';
END $$;
