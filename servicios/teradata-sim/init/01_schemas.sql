-- ============================================================
-- 01_schemas.sql
-- Crea los schemas de PostgreSQL que simulan las bases de datos
-- de Teradata en el entorno productivo.
--
-- Mapeo:
--   AR_PROD_HUB_DIM_VW  → ar_prod_hub_dim_vw
--   AR_PROD_HUB_DATA    → ar_prod_hub_data
--   AR_PROD_HUB_LOG     → ar_prod_hub_log
--   AR_PROD_HUB_WORK    → ar_prod_hub_work
--   AR_PROD_SANDBOX     → ar_prod_sandbox
--
-- Nota: PostgreSQL es case-insensitive para identificadores no quoted,
-- por lo que AR_PROD_SANDBOX y ar_prod_sandbox son equivalentes.
-- ============================================================

CREATE SCHEMA IF NOT EXISTS ar_prod_hub_dim_vw;
CREATE SCHEMA IF NOT EXISTS ar_prod_hub_data;
CREATE SCHEMA IF NOT EXISTS ar_prod_hub_log;
CREATE SCHEMA IF NOT EXISTS ar_prod_hub_work;
CREATE SCHEMA IF NOT EXISTS ar_prod_sandbox;
