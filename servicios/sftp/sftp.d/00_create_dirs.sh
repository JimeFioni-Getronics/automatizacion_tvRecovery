#!/bin/bash
# ============================================================
# 00_create_dirs.sh
# Ejecutado por atmoz/sftp después de crear el usuario TZ000212.
# Crea la estructura de directorios IPTV y archivos CSV de muestra.
#
# Ruta accesible vía SFTP (relativa al chroot del usuario):
#   /Argentina/IPTV/CALICUX/
#
# El script genera archivos CSV con datos de los últimos 6 días
# para que sftp_handler.py pueda encontrarlos al buscar por fecha.
# ============================================================

set -e

USER_HOME="/home/TZ000212"
IPTV_DIR="${USER_HOME}/Argentina/IPTV/CALICUX"

# Crear estructura de directorios
mkdir -p "${IPTV_DIR}"

# Asignar propietario (UID 1001 definido en docker-compose)
chown -R 1001:100 "${USER_HOME}/Argentina" 2>/dev/null || true
chmod 755 "${USER_HOME}/Argentina"
chmod 755 "${USER_HOME}/Argentina/IPTV"
chmod 755 "${IPTV_DIR}"

# Generar archivos CSV de muestra para los últimos 6 días
# (incluye D-5 y D-4, que son las fechas faltantes en Teradata)
for OFFSET in 6 5 4 3 2 1; do
    # Compatibilidad GNU date (Linux) vs BSD date (macOS)
    DATE=$(date -d "-${OFFSET} days" +%Y%m%d 2>/dev/null || date -v -${OFFSET}d +%Y%m%d 2>/dev/null || echo "")

    if [ -z "$DATE" ]; then
        echo "SFTP: No se pudo calcular la fecha para offset -${OFFSET}. Saltando."
        continue
    fi

    FILE="${IPTV_DIR}/CALICUX_${DATE}.csv"

    # Escribir header
    echo "FECHA,ID_USUARIO,TIPO_CONSUMO,DURACION_SEG,CANAL,SERVICIO,HORA_INICIO,HORA_FIN" > "${FILE}"

    # Generar 50 filas de datos de muestra
    for SEQ in $(seq 1 50); do
        TIPO=$([ $((SEQ % 3)) -eq 0 ] && echo "LIVE" || ([ $((SEQ % 3)) -eq 1 ] && echo "VOD" || echo "ATV"))
        DUR=$((1800 + SEQ * 72))
        CANAL=$((SEQ % 20 + 1))
        HORA_INI=$((SEQ % 24))
        HORA_FIN=$(((HORA_INI + 1) % 24))
        echo "${DATE},IPTV_USER_${SEQ},${TIPO},${DUR},CANAL_${CANAL},IPTV,${HORA_INI}:00:00,${HORA_FIN}:00:00" >> "${FILE}"
    done

    chown 1001:100 "${FILE}" 2>/dev/null || true
    echo "SFTP: Archivo generado → ${FILE}"
done

# Generar también archivo YOUBORA para el mismo rango
YOUBORA_DIR="${USER_HOME}/Argentina/OTT/YOUBORA"
mkdir -p "${YOUBORA_DIR}"
chown -R 1001:100 "${USER_HOME}/Argentina/OTT" 2>/dev/null || true
chmod 755 "${USER_HOME}/Argentina/OTT" "${YOUBORA_DIR}"

for OFFSET in 6 5 4 3 2 1; do
    DATE=$(date -d "-${OFFSET} days" +%Y%m%d 2>/dev/null || date -v -${OFFSET}d +%Y%m%d 2>/dev/null || echo "")
    [ -z "$DATE" ] && continue

    FILE="${YOUBORA_DIR}/YOUBORA_${DATE}.csv"
    echo "FECHA,ID_USUARIO,TIPO_CONSUMO,DURACION_SEG,PLATAFORMA,SERVICIO" > "${FILE}"
    for SEQ in $(seq 1 30); do
        TIPO=$([ $((SEQ % 2)) -eq 0 ] && echo "LIVE" || echo "VOD")
        DUR=$((900 + SEQ * 60))
        PLAT=$((SEQ % 3 + 1))
        echo "${DATE},OTT_USER_${SEQ},${TIPO},${DUR},PLATAFORMA_${PLAT},OTT" >> "${FILE}"
    done
    chown 1001:100 "${FILE}" 2>/dev/null || true
done

echo "=== SFTP: Inicialización completa ==="
echo "Directorio CALICUX: $(ls ${IPTV_DIR} | wc -l) archivos"
echo "Directorio YOUBORA: $(ls ${YOUBORA_DIR} | wc -l) archivos"
