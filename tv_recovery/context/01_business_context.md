# 01 — Contexto de negocio

## El problema original

La tabla `AR_PROD_HUB_DIM_VW.F_TR_Consumos_TV_D` en Teradata registra el consumo de televisión (IPTV y OTT) de los usuarios. Es una tabla crítica consultada por el negocio para métricas de audiencia y consumo.

Periódicamente, esta tabla quedaba con fechas "huecas": días donde el conteo de registros caía por debajo de 6 millones, lo que indicaba que los datos no se habían cargado correctamente.

El equipo detectaba el problema de dos formas:
1. Un usuario reportaba un incidente (como el INC000007454029 o INC000007481260 que originaron este proyecto)
2. Una revisión manual periódica del equipo técnico

Al detectar el problema, un operador debía ejecutar una secuencia de pasos manuales documentada en un archivo de Microsoft Loop llamado "Reproceso F_TR_Consumos_TV_D". Este proceso tomaba entre 30 minutos y varias horas y tenía un riesgo operativo alto en el paso de rollback.

## La causa raíz

El pipeline de datos funciona así:

```
SFTP (archivos diarios)
  ↓  [cadena previa en ControlM]
Hadoop/Hive (tablas de tráfico)
  ↓  [job HDP_GVP_D_QG — proceso 99]
GVP_CONSUMO_TV_WRK (tabla staging en Teradata)
  ↓  [cadena DW-HUB_EDW_CONSUMOS_TELEVISION]
F_TR_Consumos_TV_D (tabla final)
```

El job `HDP_GVP_D_QG` tiene una **ventana fija de solo D-1**: solo trae de Hadoop los datos de `Current_Date - 2` a `Current_Date - 1`. Esto significa que si Hadoop se atrasó más de un día en recibir los archivos del SFTP, esa ventana ya no los alcanza. El job corre, no encuentra nada nuevo, y las fechas quedan vacías en Teradata indefinidamente.

## Los dos escenarios de falla

**Escenario A — Los archivos no llegaron a Hadoop:**
La cadena de procesos previa al job falla o se atrasa. Los archivos pueden estar en el SFTP pero no en Hadoop, o directamente no estar en ningún lado.
- Si están en SFTP y la demora es ≤ 2 días: cargar en Hive y relanzar el job normalmente
- Si están en SFTP pero la demora es > 2 días: cargar en Hive + ejecutar la WA completa
- Si no están en SFTP: crear ticket al área técnica para solicitarlos

**Escenario B — Los datos están en Hadoop pero no llegaron a Teradata:**
La carga en Hadoop se completó tarde (más de 1 día después), y la ventana del job diario ya no los alcanza. Este es el caso más frecuente y el que motivó la WA original.

## El job HDP_GVP_D_QG

Es un job en ControlM que ejecuta transferencias de Hadoop a Teradata. Lee su configuración de la tabla `AR_PROD_HUB_DATA.PARAMETROS_TRANSFERENCIA_GENERICA`. Agrupa los procesos por `AGRUPADOR_CD = 'HDP_GVP_D_QG'`.

Los procesos relevantes para el recovery son:

| ID | Tabla Hadoop fuente | Tabla Teradata destino |
|----|--------------------|-----------------------|
| 99 | GVP_CONSUMO_TV_HV | GVP_CONSUMO_TV_WRK |
| 142 | GVP_PURCHASES_HV | GVP_PURCHASES_WRK |
| 143 | GVP_PRODUCTS_HV | GVP_PRODUCTS_WRK |

Los procesos 50, 51, 100, 101, 102, 103, 104 también forman parte del job pero escriben en otras tablas que NO deben tocarse durante el reproceso. Se "holdean" cambiando su `AGRUPADOR_CD` a `HDP_GVP_D_QG_HOLD` para que el job los ignore.

## El mecanismo de checkpoint

La tabla `AR_PROD_HUB_LOG.LOG_PROCESO_ULTIMA_EJECUCION` guarda para cada proceso la última fecha procesada (`FECHA_inicio_FE`) en formato `1YYMMDD`.

Por ejemplo: si hoy es 27/12/2024, el valor sería `1241227`.

El job usa este valor como punto de partida: solo procesa fechas posteriores a `FECHA_inicio_FE`. Por eso, para reprocesar fechas pasadas, hay que retroceder este checkpoint al día anterior a la fecha más antigua que se quiere reprocesar. Y al finalizar el reproceso, hay que restaurarlo al valor correcto.

## El rollback y por qué es tan crítico

Antes de este proyecto, la WA terminaba con un "Quinto paso" que requería restaurar manualmente:
1. El `FILTRO_ORIGEN` del proceso 99
2. El `AGRUPADOR_CD` de los 7 procesos holdeados
3. La tabla WRK (vaciarla)
4. El `FECHA_inicio_FE` del proceso 291486

Si cualquiera de estos pasos se olvidaba o ejecutaba mal, el job diario del día siguiente se comportaba incorrectamente: podría no traer nuevos datos, traer datos duplicados, o tener procesos holdeados permanentemente.

Este proyecto garantiza el rollback automáticamente, incluso ante interrupciones.

## Restricciones operativas

- El reproceso debe completarse antes de las 12:00 para no interferir con la carga diaria
- Si se ejecuta después de las 12:00, hay que holdear la cadena completa `DW-HUB_EDW_CONSUMOS_TELEVISION`
- El job `HDP_GVP_D_QG` tiene predecesores del sistema Movistar Play que deben completarse primero
- El script de automatización corre a las 07:00 para garantizar que termine antes de las 12:00
