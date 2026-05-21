# 03 — Modelo de datos

## Tablas en Teradata

### Tabla de control principal (la que monitorea el usuario)
```
AR_PROD_HUB_DIM_VW.F_TR_Consumos_TV_D
  Fecha_Inicio_Consumo_TV_ID   ← fecha en formato YYYYMMDD
  [otros campos de consumo]

Query de control del usuario:
  SELECT fecha_id, COUNT(Fecha_Inicio_Consumo_TV_ID) as cant
  FROM AR_PROD_HUB_DIM_VW.D_CALENDARIO D
  LEFT JOIN AR_PROD_HUB_DIM_VW.F_TR_Consumos_TV_D f
    ON f.Fecha_Inicio_Consumo_TV_ID = d.fecha_id
  WHERE fecha_id BETWEEN CURRENT_DATE - 20 AND CURRENT_DATE - 2
  GROUP BY 1
  HAVING cant < 6000000;
```

### Tabla de parámetros del job
```
AR_PROD_HUB_DATA.PARAMETROS_TRANSFERENCIA_GENERICA
  Transferencia_ID    ← identificador del proceso (99, 142, 143, etc.)
  AGRUPADOR_CD        ← grupo del job ('HDP_GVP_D_QG' o 'HDP_GVP_D_QG_HOLD')
  TABLA_ORIGEN        ← tabla fuente en Hadoop
  TABLA_DESTINO       ← tabla destino en Teradata
  CAMPOS_ORIGEN       ← campos a leer de Hadoop
  CAMPOS_DESTINO      ← campos a escribir en Teradata
  FILTRO_ORIGEN       ← filtro SQL de fechas (esto es lo que modifica el recovery)

Procesos del recovery:
  ID 99:  FILTRO_ORIGEN = 'And Fecha between (Current_Date - 2) / 1 + 19000000 AND (Current_Date - 1) / 1 + 19000000'
  ID 142: FILTRO_ORIGEN = 'And fecha >= cast((CURRENT_DATE - 10) as int) + 19000000'
  ID 143: FILTRO_ORIGEN = 'And fecha >= cast((CURRENT_DATE - 10) as int) + 19000000'

Procesos que se holdean (AGRUPADOR_CD cambia a HDP_GVP_D_QG_HOLD):
  ID 50:  F_TR_GVP_IPTV_LOGIN_HV → F_TR_GVP_IPTV_LOGIN_WRK
  ID 51:  F_TR_GVP_OTT_LOGIN_HV  → F_TR_GVP_OTT_LOGIN_WRK
  ID 100: GVP_CHANNELS_HV        → GVP_CHANNELS_WRK
  ID 101: GVP_COMMON_EPGFILE_HV  → GVP_COMMON_EPGFILE_TV_WRK
  ID 102: GVP_CONTENTCATEGORIES_HV → GVP_CONTENTCATEGORIES_WRK
  ID 103: GVP_COMMON_DEVICESTYPE_HV → GVP_DEVICETYPE_WRK
  ID 104: GVP_MOVIES_HV          → GVP_MOVIES_WRK
```

### Tabla de checkpoint
```
AR_PROD_HUB_LOG.LOG_PROCESO_ULTIMA_EJECUCION
  PROCESO_ID        ← 291486 para F_TR_Consumos_TV_D
  FECHA_inicio_FE   ← última fecha procesada en formato 1YYMMDD

Formato 1YYMMDD:
  Quitar el '20' del año y agregar '1' adelante
  Ejemplo: 27/12/2024 → 1241227
  Ejemplo: 05/05/2025 → 1250505

Durante el recovery se retrocede al día anterior a la fecha mínima a reprocesar.
Ejemplo: si la fecha mínima es 20250629, FECHA_inicio_FE se pone en 1250628.
```

### Tabla staging de consumo TV
```
AR_PROD_HUB_WORK.GVP_CONSUMO_TV_WRK
  Fecha                        ← fecha en formato YYYYMMDD
  Fecha_Inicio_Consumo_FH
  Fecha_Fin_Consumo_FH
  Tipo_Consumo_TV_CD
  Duracion_Consumo_NR
  [otros 20 campos aproximadamente]

Esta tabla se vacía antes del reproceso y se valida después del job.
El recovery es exitoso si contiene datos para todas las fechas faltantes.
```

### Tablas de backup (se crean por ejecución)
```
AR_PROD_SANDBOX.PARAMETROS_TRANSFERENCIA_GENERICA_BKP_{EXECUTION_ID}
AR_PROD_SANDBOX.LOG_PROCESO_ULTIMA_EJECUCION_BKP_{EXECUTION_ID}

Se crean antes de modificar nada. EXECUTION_ID es un código de 8 caracteres
(ejemplo: A3F72B1C). Son permanentes hasta que alguien las elimine manualmente.
```

### Tabla de log del recovery (creada por setup_teradata.sql)
```
AR_PROD_SANDBOX.TV_RECOVERY_LOG
  EXECUTION_ID      VARCHAR(50)    ← 8 caracteres únicos por ejecución
  FECHA_EJECUCION   TIMESTAMP(0)
  ESTADO            VARCHAR(50)    ← ver lista de estados en 02_architecture.md
  FECHAS_FALTANTES  VARCHAR(500)   ← lista separada por comas (ej: "20250417,20250422")
  DETALLE           VARCHAR(2000)  ← info adicional o mensaje de error
  TIPO_RECOVERY     VARCHAR(20)    ← 'SHORT' o 'LONG'
```

---

## Tablas en Hadoop/Hive

### Tablas fuente que se verifican antes del recovery
```
trafico.gvp_iptv_calicux    ← consumo IPTV (Calicux)
trafico.gvp_ott_youbora     ← consumo OTT (Youbora)
trafico.gvp_iptv_users      ← usuarios IPTV
trafico.gvp_ott_users       ← usuarios OTT

Todas tienen partición por columna 'day' en formato YYYYMMDD.
Query de verificación:
  SELECT day, COUNT(*) FROM trafico.gvp_iptv_calicux
  WHERE day IN (20250417, 20250422)
  GROUP BY day;
```

---

## Archivos en SFTP

```
Host:      10.25.205.59
Usuario:   TZ000212
Ruta base: /Argentina/IPTV/CALICUX/

Los archivos se depositan diariamente con nombres que contienen la fecha
en formato YYYYMMDD. La convención exacta de nombres debe confirmarse
con el área técnica (ver context/04_pending_work.md).
```

---

## Cadena de jobs en ControlM

```
Cadena: DW-HUB_EDW_CONSUMOS_TELEVISION

Jobs que se ejecutan durante el recovery (en este orden):
  1. GVP_Consumos_LIVE_WRK       (paso 1: procesamiento)
  2. GVP_Consumos_ATV_WRK        (paso 1: procesamiento)
  3. GVP_Consumos_VOD_WRK        (paso 1: procesamiento)
  4. GVP_Suscripcion_Fechas_TV   (paso 2: suscripciones)
  5. D_Suscripcion_Fechas_TV_UPD (paso 3: actualización dimensión)
  6. F_TR_Consumos_TV_D          (paso 4: carga tabla final)
  7. F_AS_Sesiones_TV_M          (paso 5: agregado mensual)

El job de transferencia que va antes de todos:
  HDP_GVP_D_QG (ejecuta procesos 99, 142, 143 en el recovery)
```
