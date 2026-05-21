# Credenciales del Entorno de Simulación — TV Recovery

> **Solo para uso en el entorno local de pruebas.**
> Nunca usar estas credenciales en producción.

---

## Servicios y credenciales

### Teradata (simulado con PostgreSQL)

| Parámetro   | Valor              |
|-------------|--------------------|
| Host        | `localhost`        |
| Puerto      | `5432`             |
| Base de datos | `teradata_sim`   |
| Usuario     | `tvrecovery`       |
| Contraseña  | `tv_recovery_pass_2024` |

Cliente recomendado: DBeaver, pgAdmin, o `psql -h localhost -U tvrecovery -d teradata_sim`

Schemas disponibles (equivalen a las bases de datos Teradata):
- `ar_prod_hub_dim_vw` → tablas D_CALENDARIO, F_TR_Consumos_TV_D
- `ar_prod_hub_data`   → PARAMETROS_TRANSFERENCIA_GENERICA
- `ar_prod_hub_log`    → LOG_PROCESO_ULTIMA_EJECUCION
- `ar_prod_hub_work`   → GVP_CONSUMO_TV_WRK
- `ar_prod_sandbox`    → TV_RECOVERY_LOG, tablas de backup

---

### Hive (Apache Hive 4 standalone)

| Parámetro   | Valor        |
|-------------|--------------|
| Host        | `localhost`  |
| Puerto HiveServer2 | `10000` |
| Puerto Web UI | `10002`    |
| Usuario     | `hive`       |
| Contraseña  | *(sin contraseña — modo NOSASL)* |
| Base de datos | `trafico`  |

Acceso via Beeline:
```
beeline -u 'jdbc:hive2://localhost:10000/trafico'
```

Web UI: http://localhost:10002

Tablas disponibles en `trafico`:
- `gvp_iptv_calicux`
- `gvp_ott_youbora`
- `gvp_iptv_users`
- `gvp_ott_users`

---

### SFTP

| Parámetro      | Valor              |
|----------------|--------------------|
| Host           | `localhost`        |
| Puerto         | `2222`             |
| Usuario        | `TZ000212`         |
| Contraseña     | `sftp_test_123`    |
| Ruta IPTV      | `/Argentina/IPTV/CALICUX/` |
| Ruta OTT       | `/Argentina/OTT/YOUBORA/`  |

Acceso manual:
```
sftp -P 2222 TZ000212@localhost
```

Archivos generados automáticamente al iniciar: `CALICUX_YYYYMMDD.csv` para los últimos 6 días.

---

### ControlM (Mock API)

| Parámetro   | Valor                  |
|-------------|------------------------|
| URL base    | `http://localhost:8443/automation-api` |
| Usuario     | `ctmadmin`             |
| Contraseña  | `ctm_mock_pass_2024`   |
| Job simulado | `HDP_GVP_D_QG`        |

> **Nota:** Por defecto `mock_mode: true` en `config_test.yaml`. El mock server Docker se usa solo si se cambia a `mock_mode: false`.

Health check: http://localhost:8443/automation-api/health

---

### MailHog (SMTP de pruebas)

| Parámetro   | Valor          |
|-------------|----------------|
| SMTP Host   | `localhost`    |
| SMTP Puerto | `2525`         |
| Usuario     | *(sin auth)*   |
| Contraseña  | *(sin auth)*   |

Web UI para ver mails capturados: **http://localhost:8025**

Los mails que envía el script (inicio de recovery, errores, finalización) aparecen aquí en tiempo real.

---

## Escenario de simulación por defecto

Al iniciar `docker-compose up -d`, el estado inicial es:

| Tabla | Estado |
|-------|--------|
| `D_CALENDARIO` | 30 fechas desde hoy-29 hasta hoy |
| `F_TR_Consumos_TV_D` | 200 registros por fecha **excepto** hoy-5 y hoy-4 (0 registros) |
| `GVP_CONSUMO_TV_WRK` | Vacía |
| `PARAMETROS_TRANSFERENCIA_GENERICA` | 10 procesos configurados (99, 50, 51, 100-104, 142, 143) |
| `LOG_PROCESO_ULTIMA_EJECUCION` | Checkpoint proceso 291486 = ayer |
| Hive `gvp_iptv_calicux` | Datos para días D-1 a D-6 (incluye D-4 y D-5) |

**Resultado esperado al ejecutar `python main.py`:**
1. Detector encuentra hoy-5 y hoy-4 con 0 registros (< umbral 100)
2. Hadoop checker confirma datos en Hive para esas fechas
3. Se clasifica como LONG RECOVERY (>2 días de antigüedad)
4. Backup, modificación de parámetros, vaciado WRK, rollback garantizado
5. Mail de resultado visible en http://localhost:8025

---

## Variantes de escenario

### Probar SHORT RECOVERY
Eliminar solo hoy-2 o hoy-1 de `F_TR_Consumos_TV_D`:
```sql
DELETE FROM ar_prod_hub_dim_vw.f_tr_consumos_tv_d
WHERE fecha_inicio_consumo_tv_id = to_char(CURRENT_DATE - 1, 'YYYYMMDD')::INT;
```

### Probar path SFTP (datos NO en Hive)
Eliminar los datos de D-5 y D-4 en Hive:
```sql
-- Ejecutar en Beeline (puerto 10000)
DELETE FROM trafico.gvp_iptv_calicux WHERE day IN (
    CAST(date_format(date_sub(current_date(), 5), 'yyyyMMdd') AS INT),
    CAST(date_format(date_sub(current_date(), 4), 'yyyyMMdd') AS INT)
);
-- Repetir para las otras 3 tablas
```

### Resetear el entorno
```bash
docker-compose down -v   # Borra volúmenes
docker-compose up -d     # Recrea desde cero con seed data fresco
```
