# 04 — Trabajo pendiente y decisiones abiertas

## Pendiente de implementación

### 1. Integración real con ControlM API (BLOQUEANTE)
**Archivo:** `modules/controlm_client.py`
**Estado:** En modo mock. La API de ControlM no está documentada.
**Contacto:** Equipo de DataStage / infraestructura ControlM

Cuando llegue la documentación, implementar:

```python
def _lanzar_job_real(self) -> Optional[str]:
    # POST al endpoint de ControlM para ejecutar HDP_GVP_D_QG
    # Retornar el run_id del job lanzado

def _monitorear_job_real(self, run_id: str) -> bool:
    # GET polling del estado del job
    # Manejar reintentos ante error code 9134 (timeout DataStage)
    # Respetar self.max_reintentos y self.timeout

def _lanzar_job_cadena_real(self, nombre_job: str) -> bool:
    # Lanzar un job individual de la cadena DW-HUB_EDW_CONSUMOS_TELEVISION
    # Esperar a que termine antes de retornar
```

Al activar el modo real: cambiar `mock_mode: false` en `config.yaml`.

**IMPORTANTE:** La interfaz pública no debe cambiar. El resto del código llama solo a
`lanzar_job()`, `monitorear_job()`, `lanzar_job_cadena()`.

---

### 2. Ajuste de nombres de archivos SFTP
**Archivo:** `modules/sftp_handler.py` → método `buscar_archivos_por_fechas()`
**Estado:** La búsqueda actual busca la fecha YYYYMMDD en el nombre del archivo.

Confirmar con el área técnica la convención real de nombres. Ejemplo hipotético:
```
CALICUX_20250417_001.csv
CALICUX_20250417_002.csv
```

Si el formato es diferente, ajustar el filtro:
```python
# Actual (genérico):
archivos_fecha = [a for a in archivos_disponibles if fecha_str in a]

# Ajustar según convención real, por ejemplo:
archivos_fecha = [a for a in archivos_disponibles
                  if re.match(f"CALICUX_{fecha_str}_\\d+\\.csv", a)]
```

---

### 3. Ajuste de tabla destino en Hive
**Archivo:** `modules/hive_loader.py` → método `_determinar_tabla_destino()`
**Estado:** Usa el nombre del archivo para determinar la tabla Hive destino.

Confirmar con el área técnica qué archivos del SFTP corresponden a cada tabla de Hive:
```
CALICUX_* → trafico.gvp_iptv_calicux    ← confirmar
YOUBORA_* → trafico.gvp_ott_youbora     ← confirmar
IPTV_USER_* → trafico.gvp_iptv_users   ← confirmar
OTT_USER_* → trafico.gvp_ott_users     ← confirmar
```

---

### 4. Tests unitarios
**Directorio a crear:** `tests/`

Tests prioritarios por módulo:

**`tests/test_detector.py`**
- `test_sin_fechas_faltantes()` → retorna `([], "NONE")`
- `test_fechas_short_recovery()` → fechas dentro de 2 días → tipo `SHORT`
- `test_fechas_long_recovery()` → fecha > 2 días → tipo `LONG`
- `test_calcular_fecha_inicio_fe_normal()` → `20250629` → `1250628`
- `test_calcular_fecha_inicio_fe_fin_de_mes()` → `20250901` → `1250831`
- `test_calcular_fecha_inicio_fe_fin_de_anno()` → `20260101` → `1251231`
- `test_construir_filtro_origen()` → lista de fechas → string SQL correcto

**`tests/test_teradata_ops.py`**
- `test_rollback_completo_exitoso()` → los 4 pasos se ejecutan en orden
- `test_rollback_continua_si_un_paso_falla()` → si el paso 2 falla, los pasos 3 y 4 igual se ejecutan
- `test_validar_wrk_ok()` → todas las fechas presentes → True
- `test_validar_wrk_falta_fecha()` → fecha ausente → False

**`tests/test_state_manager.py`**
- `test_escribe_en_teradata_y_json()` → ambos registros creados
- `test_json_como_fallback_si_teradata_falla()` → si Teradata lanza excepción, JSON se escribe igual
- `test_detecta_ejecucion_previa_incompleta()` → estado PARAMETROS_MODIFICADOS detectado
- `test_no_detecta_ejecucion_completada()` → estado FINALIZADO no es "incompleto"

**`tests/test_long_recovery.py`**
- `test_flujo_exitoso_completo()` → todos los pasos ejecutados en orden
- `test_rollback_ejecuta_si_falla_en_job()` → falla en JOB_LANZADO → rollback llamado
- `test_rollback_ejecuta_si_falla_en_cadena()` → falla en CADENA_EJECUTADA → rollback llamado
- `test_rollback_ejecuta_si_falla_en_validacion_wrk()` → falla en validar_wrk → rollback llamado
- `test_notificacion_error_con_rollback_exitoso()` → mail enviado con rollback_exitoso=True
- `test_notificacion_error_con_rollback_fallido()` → mail enviado con rollback_exitoso=False

---

### 5. Argumentos de línea de comandos en main.py
**Archivo:** `main.py`
**Estado:** No implementado.

Agregar con `argparse`:
```python
parser.add_argument('--config', default='config/config.yaml')
parser.add_argument('--dry-run', action='store_true',
                    help='Detectar y mostrar fechas faltantes sin ejecutar el recovery')
parser.add_argument('--force-dates', nargs='+', type=int,
                    help='Forzar reproceso de fechas específicas (ej: --force-dates 20250417 20250418)')
```

---

### 6. Validación de accesos
Confirmar antes del deploy:
- [ ] Acceso SFTP programático desde el servidor donde correrá el script
- [ ] Acceso a Hive desde el mismo servidor (pyhive + thrift)
- [ ] Permisos en Teradata para CREATE TABLE en AR_PROD_SANDBOX
- [ ] Permisos en Teradata para UPDATE en AR_PROD_HUB_DATA y AR_PROD_HUB_LOG
- [ ] Configuración de Rundeck: usuario, schedule, working directory

---

### 7. Deploy en Rundeck
**Estado:** Pendiente.

Pasos:
1. Copiar el proyecto al servidor donde corre Rundeck
2. Instalar dependencias: `pip install -r requirements.txt`
3. Ejecutar `setup_teradata.sql` para crear `TV_RECOVERY_LOG`
4. Completar `config/config.yaml` con credenciales reales
5. Crear el job en Rundeck con schedule `0 0 7 * * ?`
6. Hacer una ejecución de prueba en horario no crítico

---

## Decisiones abiertas

### ¿Holdear la cadena completa si el recovery corre después de las 12:00?
El documento original menciona que si el reproceso se hace después del mediodía, hay que holdear la cadena completa `DW-HUB_EDW_CONSUMOS_TELEVISION`. El script actual no implementa esta lógica porque corre a las 07:00 y debería terminar siempre antes de las 12:00. Si se agrega un mecanismo para ejecutarlo en cualquier horario, esta lógica deberá implementarse en `main.py`.

### ¿Limpiar las tablas de backup automáticamente?
Cada ejecución crea dos tablas en `AR_PROD_SANDBOX` con el `execution_id` en el nombre. Actualmente no hay limpieza automática. Decidir si se agregan a un proceso de cleanup periódico o si se eliminan manualmente.

### ¿Cuántos días hacia atrás verificar en la detección?
Actualmente `dias_deteccion: 20` en `config.yaml`. El documento original menciona una query que revisa hasta 120 días hacia atrás. Si se quiere detectar problemas más antiguos, cambiar ese parámetro. Tener en cuenta que más días = más tiempo de la query de detección.

### ¿Qué hacer si el short recovery falla?
Actualmente si el short recovery falla (el job no carga los datos esperados), se notifica el error y termina. Una mejora posible sería hacer una segunda verificación de la WRK y, si los datos no están, intentar el long recovery automáticamente.
