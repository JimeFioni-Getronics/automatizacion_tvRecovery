# Entorno de simulación — TV Recovery

Simula todos los servicios externos que necesita el proyecto `tv_recovery`
para ejecutarse sin conectarse a infraestructura real.

## Servicios incluidos

| Servicio | Imagen | Puerto | Propósito |
|----------|--------|--------|-----------|
| Teradata (sim) | `postgres:16` | 5432 | Reemplaza Teradata con PostgreSQL |
| Hive | `apache/hive:4.0.0` | 10000, 10002 | Hadoop/HiveServer2 real |
| SFTP | `atmoz/sftp` | 2222 | Servidor SFTP con archivos de muestra |
| ControlM mock | Flask custom | 8443 | API REST simulada |
| MailHog | `mailhog/mailhog` | 2525, 8025 | Captura emails de prueba |

---

## Requisitos previos

- Docker Desktop para Windows (con WSL2)
- Python 3.8+
- `pip install psycopg2-binary pyhive thrift thrift-sasl pyyaml paramiko requests`

---

## Pasos para levantar el entorno

### 1. Iniciar los contenedores

```bash
cd servicios
docker-compose up -d
```

Esperar ~2 minutos para que Hive termine de inicializar.
Verificar que todo esté sano:

```bash
docker-compose ps
docker-compose logs hive-init   # Verificar que diga "Hive init completado OK"
```

### 2. Instalar el shim de compatibilidad Teradata → PostgreSQL

```bash
# Desde la raíz del repositorio
copy servicios\teradatasql_shim\teradatasql.py tv_recovery\teradatasql.py
```

Este archivo intercepta `import teradatasql` y redirige las conexiones
a PostgreSQL automáticamente. El proyecto no requiere ninguna modificación.

### 3. Configurar el entorno de pruebas

```bash
# Renombrar el config de pruebas como config activo
copy tv_recovery\config\config_test.yaml tv_recovery\config\config.yaml
```

> El `config.yaml` original de producción (con hosts reales) queda intacto
> en el repositorio. Solo cambias cuál usas localmente.

### 4. Ejecutar el script

```bash
cd tv_recovery
python main.py
```

### 5. Ver resultados

- **Logs**: `tv_recovery/logs/recovery_YYYYMMDD_HHMMSS.log`
- **Emails**: http://localhost:8025 (MailHog web UI)
- **Estado en PostgreSQL**:
  ```sql
  SELECT * FROM ar_prod_sandbox.tv_recovery_log ORDER BY fecha_ejecucion DESC;
  ```

---

## Verificar los servicios individualmente

```bash
# PostgreSQL (Teradata sim)
docker exec tv_teradata_sim psql -U tvrecovery -d teradata_sim \
  -c "SELECT COUNT(*) FROM ar_prod_hub_dim_vw.d_calendario;"

# Hive
docker exec tv_hive beeline -u 'jdbc:hive2://localhost:10000/trafico' \
  -e "SELECT day, COUNT(*) FROM gvp_iptv_calicux GROUP BY day ORDER BY day;"

# SFTP (listar archivos)
sftp -P 2222 TZ000212@localhost
# password: sftp_test_123
# sftp> ls /Argentina/IPTV/CALICUX/

# ControlM mock
curl http://localhost:8443/automation-api/health

# MailHog
start http://localhost:8025
```

---

## Detener y resetear

```bash
# Solo detener (conserva datos)
docker-compose stop

# Detener y borrar contenedores
docker-compose down

# Resetear completamente (borra volúmenes y datos)
docker-compose down -v
docker-compose up -d
```

---

## Variables de entorno del shim (opcionales)

Si cambiás las credenciales de PostgreSQL, configurar antes de ejecutar:

```bash
set TD_SIM_HOST=localhost
set TD_SIM_PORT=5432
set TD_SIM_DB=teradata_sim
set TD_SIM_USER=tvrecovery
set TD_SIM_PASS=tv_recovery_pass_2024
```

---

## Ver CREDENCIALES.md para el listado completo de usuarios y contraseñas.
