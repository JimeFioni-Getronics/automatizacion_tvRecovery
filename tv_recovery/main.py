"""
main.py
Punto de entrada del proceso de recovery automatico de F_TR_Consumos_TV_D.
Implementa el arbol de decision completo y orquesta todos los modulos.

Ejecutar desde Rundeck diariamente a las 07:00.
"""

import json
import logging
import os
import sys
import yaml
import teradatasql
from datetime import datetime, timedelta

# Agregar el directorio raiz al path para importar modulos
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from modules.detector import Detector
from modules.hadoop_checker import HadoopChecker
from modules.sftp_handler import SFTPHandler
from modules.hive_loader import HiveLoader
from modules.controlm_client import ControlMClient
from modules.teradata_ops import TeradataOps
from modules.state_manager import StateManager
from modules.notifier import Notifier
from recovery.short_recovery import ShortRecovery
from recovery.long_recovery import LongRecovery

# ================================================================
# CONFIGURACION DE LOGGING
# ================================================================

def configurar_logging():
    os.makedirs("logs", exist_ok=True)
    log_filename = f"logs/recovery_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        handlers=[
            logging.FileHandler(log_filename, encoding="utf-8"),
            logging.StreamHandler(sys.stdout)
        ]
    )
    return logging.getLogger(__name__)


# ================================================================
# CARGA Y VALIDACION DE CONFIGURACION
# ================================================================

_REQUIRED_CONFIG_KEYS = [
    ("teradata", ["host", "user", "password", "database"]),
    ("sftp", ["host", "port", "user", "password", "base_path", "local_download_path"]),
    ("hive", ["host", "port", "user", "database"]),
    ("controlm", ["api_url", "user", "password", "job_name", "mock_mode"]),
    ("notificaciones", ["smtp_host", "smtp_port", "destinatarios", "remitente"]),
    ("recovery", ["umbral_registros", "dias_deteccion", "dias_short_recovery",
                  "max_reintentos_job", "intervalo_polling_job", "timeout_job"]),
    ("procesos", ["recovery", "holdear", "proceso_id_log", "transferencia_id_recovery"]),
    ("tablas", ["parametros", "log_ejecucion", "wrk_consumo", "destino_control",
                "calendario", "recovery_log", "backup_parametros", "backup_log_ejecucion"]),
    ("cadena_jobs", None),
    ("filtro_origen_original", None),
    ("agrupador_cd_original", None),
    ("agrupador_cd_hold", None),
    ("hadoop_tablas_fuente", None),
]


def cargar_config(path: str = "config/config.yaml") -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def validar_config(config: dict):
    """
    Valida que todas las keys requeridas existan en el config.
    Falla rapido con un mensaje claro si falta algo.
    """
    errores = []
    for key, subkeys in _REQUIRED_CONFIG_KEYS:
        if key not in config:
            errores.append(f"Falta seccion '{key}' en config.yaml")
        elif subkeys and isinstance(config[key], dict):
            for sk in subkeys:
                if sk not in config[key]:
                    errores.append(f"Falta '{key}.{sk}' en config.yaml")
    if errores:
        raise ValueError("Errores en config.yaml:\n" + "\n".join(f"  - {e}" for e in errores))


# ================================================================
# LOCK DE PROCESO (evita dos instancias simultaneas)
# ================================================================

_LOCK_FILE = "/tmp/tv_recovery/tv_recovery.lock"
_LOCK_MAX_MINUTOS = 120   # si el lock tiene mas de 2 horas, se considera huerfano


def _adquirir_lock(logger) -> bool:
    """
    Crea un archivo de lock con el PID del proceso actual.
    Retorna True si se adquirio el lock, False si ya hay una instancia corriendo.
    El lock se considera huerfano si tiene mas de _LOCK_MAX_MINUTOS minutos.
    """
    os.makedirs(os.path.dirname(_LOCK_FILE), exist_ok=True)

    if os.path.exists(_LOCK_FILE):
        try:
            with open(_LOCK_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            inicio = datetime.fromisoformat(data.get("timestamp", ""))
            edad = datetime.now() - inicio
            if edad < timedelta(minutes=_LOCK_MAX_MINUTOS):
                logger.error(
                    f"Ya hay una instancia de tv_recovery en ejecucion "
                    f"(PID {data.get('pid')}, iniciada {inicio.strftime('%d/%m/%Y %H:%M')}). "
                    "Abortando para evitar ejecuciones simultaneas."
                )
                return False
            else:
                logger.warning(
                    f"Lock file antiguo encontrado (PID {data.get('pid')}, "
                    f"{int(edad.total_seconds() / 60)} min). Eliminando lock huerfano."
                )
        except Exception as e:
            logger.warning(f"Lock file ilegible, sobreescribiendo: {e}")

    # Escribir lock
    try:
        with open(_LOCK_FILE, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "timestamp": datetime.now().isoformat()}, f)
    except Exception as e:
        logger.warning(f"No se pudo crear lock file: {e}. Continuando sin lock.")
    return True


def _liberar_lock():
    """Elimina el archivo de lock al finalizar."""
    try:
        if os.path.exists(_LOCK_FILE):
            os.remove(_LOCK_FILE)
    except Exception:
        pass


# ================================================================
# CONEXIONES
# ================================================================

def conectar_teradata(config: dict):
    td_config = config["teradata"]
    return teradatasql.connect(
        host=td_config["host"],
        user=td_config["user"],
        password=td_config["password"]
    )


def conectar_hive(config: dict):
    """
    Conecta a Hive usando pyhive.
    Requiere: pip install pyhive thrift thrift-sasl
    """
    try:
        from pyhive import hive
        hive_config = config["hive"]
        return hive.connect(
            host=hive_config["host"],
            port=hive_config["port"],
            username=hive_config["user"],
            database=hive_config["database"],
            auth="NOSASL"
        )
    except ImportError:
        raise ImportError("Libreria 'pyhive' no instalada. Ejecutar: pip install pyhive thrift thrift-sasl")


# ================================================================
# ARBOL DE DECISION PRINCIPAL
# ================================================================

def main():
    logger = configurar_logging()
    logger.info("=" * 60)
    logger.info("TV RECOVERY - Inicio de ejecucion")
    logger.info(f"Fecha/hora: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}")
    logger.info("=" * 60)

    # --- Adquirir lock de proceso ---
    if not _adquirir_lock(logger):
        sys.exit(1)

    try:
        _ejecutar(logger)
    finally:
        _liberar_lock()


def _ejecutar(logger):
    """Logica principal, separada para garantizar que el lock se libere siempre."""

    # --- Cargar y validar configuracion ---
    config = cargar_config()
    validar_config(config)

    # --- Inicializar notifier (no requiere conexiones) ---
    notifier = Notifier(config)

    # --- Conectar a Teradata ---
    logger.info("Conectando a Teradata...")
    td_conn = conectar_teradata(config)
    td_ops = TeradataOps(td_conn, config)

    # --- Inicializar State Manager ---
    state_manager = StateManager(td_conn, config)

    # ----------------------------------------------------------------
    # VERIFICAR SI HAY UNA EJECUCION PREVIA INCOMPLETA
    # Ante fallas anteriores, ejecutar rollback antes de continuar
    # ----------------------------------------------------------------
    ejecucion_previa = state_manager.verificar_ejecucion_previa()
    if ejecucion_previa:
        logger.warning(f"Ejecucion previa incompleta detectada: {ejecucion_previa}")

        if ejecucion_previa.get("tipo_recovery") == "SHORT":
            # SHORT recovery nunca modifica parametros de Teradata,
            # por lo que no necesita rollback: solo marcar como resuelto.
            logger.info(
                "La ejecucion previa era SHORT RECOVERY. "
                "No modifica parametros de Teradata — no se requiere rollback."
            )
            state_manager.marcar_ejecucion_previa_resuelta(ejecucion_previa["execution_id"])
        else:
            logger.warning("Ejecutando rollback de la ejecucion previa antes de continuar...")

            # Usar los valores guardados en el JSON de estado de la ejecucion previa.
            # Si no estan disponibles, usar fallbacks con aviso prominente.
            fecha_fe_rollback = ejecucion_previa.get("fecha_inicio_fe_original")
            filtro_rollback = ejecucion_previa.get("filtro_origen_original")

            if fecha_fe_rollback is None:
                logger.warning(
                    "fecha_inicio_fe_original no encontrada en estado previo. "
                    "Usando valor actual de Teradata como fallback."
                )
                fecha_fe_rollback = _obtener_fecha_fe_actual(td_ops)

            if filtro_rollback is None:
                logger.warning(
                    "filtro_origen_original no encontrado en estado previo. "
                    "Se usara el valor de config como fallback en el rollback."
                )

            rollback_ok = td_ops.ejecutar_rollback_completo(
                fecha_fe_rollback,
                filtro_origen_original=filtro_rollback
            )
            if rollback_ok:
                state_manager.marcar_ejecucion_previa_resuelta(ejecucion_previa["execution_id"])
                logger.info("Rollback de ejecucion previa completado. Continuando con nueva ejecucion.")
            else:
                logger.error("No se pudo completar el rollback de la ejecucion previa. Abortando.")
                notifier.notificar_error(
                    ejecucion_previa["execution_id"],
                    ejecucion_previa["estado"],
                    "Rollback de ejecucion previa fallido al iniciar nueva ejecucion",
                    False,
                    ejecucion_previa.get("fechas_faltantes", "").split(",")
                )
                sys.exit(1)

    # ----------------------------------------------------------------
    # PASO 1: DETECCION DE FECHAS FALTANTES
    # ----------------------------------------------------------------
    logger.info("\n--- PASO 1: Detectando fechas faltantes en Teradata ---")
    detector = Detector(td_conn, config)
    fechas_faltantes, tipo_recovery = detector.detectar_fechas_faltantes()

    if tipo_recovery == "NONE":
        logger.info("No hay fechas faltantes. El proceso termina sin accion.")
        return

    logger.info(f"Fechas faltantes: {fechas_faltantes} | Tipo: {tipo_recovery}")

    # ----------------------------------------------------------------
    # PASO 2: VERIFICAR SI LOS DATOS ESTAN EN HADOOP
    # ----------------------------------------------------------------
    logger.info("\n--- PASO 2: Verificando disponibilidad en Hadoop ---")
    hive_conn = conectar_hive(config)
    hadoop_checker = HadoopChecker(hive_conn, config)
    datos_en_hadoop = hadoop_checker.todas_las_fechas_disponibles(fechas_faltantes)

    if not datos_en_hadoop:
        # ----------------------------------------------------------------
        # PASO 3: BUSCAR ARCHIVOS EN SFTP
        # ----------------------------------------------------------------
        logger.warning("Datos NO disponibles en Hadoop. Buscando en SFTP...")
        logger.info("\n--- PASO 3: Verificando archivos en SFTP ---")
        sftp_handler = SFTPHandler(config)
        fechas_sin_archivos = sftp_handler.obtener_archivos_faltantes(fechas_faltantes)

        if fechas_sin_archivos:
            # ----------------------------------------------------------------
            # PASO 3b: ARCHIVOS NO ESTAN EN SFTP -> NOTIFICAR Y TERMINAR
            # ----------------------------------------------------------------
            logger.error(f"Archivos NO encontrados en SFTP para fechas: {fechas_sin_archivos}")
            archivos_descripcion = [
                f"Archivos para fecha {f} no encontrados en {config['sftp']['base_path']}"
                for f in fechas_sin_archivos
            ]
            notifier.notificar_archivos_no_encontrados(
                state_manager.execution_id,
                fechas_faltantes,
                archivos_descripcion
            )
            logger.info("Notificacion enviada. Se requiere crear ticket al area tecnica.")
            sys.exit(0)

        # ----------------------------------------------------------------
        # PASO 4: CARGAR ARCHIVOS EN HIVE
        # ----------------------------------------------------------------
        logger.info("\n--- PASO 4: Descargando archivos del SFTP y cargando en Hive ---")
        archivos_por_fecha = sftp_handler.buscar_archivos_por_fechas(fechas_faltantes)
        archivos_locales = sftp_handler.descargar_archivos(archivos_por_fecha)

        hive_loader = HiveLoader(hive_conn, config)
        try:
            hive_loader.cargar_archivos(archivos_locales)
        except RuntimeError as e:
            logger.error(f"Error al cargar archivos en Hive: {e}. Abortando.")
            notifier.notificar_error(
                state_manager.execution_id, "CARGA_HIVE",
                str(e), True, fechas_faltantes
            )
            sys.exit(1)

        logger.info("Archivos cargados en Hive exitosamente. Continuando con recovery...")

    # ----------------------------------------------------------------
    # PASO 5: EJECUTAR RECOVERY SEGUN TIPO
    # ----------------------------------------------------------------
    controlm = ControlMClient(config)

    if tipo_recovery == "SHORT":
        logger.info("\n--- PASO 5: Ejecutando SHORT RECOVERY (<=2 dias) ---")
        recovery = ShortRecovery(controlm, state_manager, notifier, config)
        exito = recovery.ejecutar(fechas_faltantes)

    else:  # LONG
        logger.info("\n--- PASO 5: Ejecutando LONG RECOVERY (>2 dias) ---")
        recovery = LongRecovery(td_ops, controlm, state_manager, notifier, config)
        exito = recovery.ejecutar(fechas_faltantes)

    # ----------------------------------------------------------------
    # RESULTADO FINAL
    # ----------------------------------------------------------------
    if exito:
        logger.info("\n" + "=" * 60)
        logger.info("TV RECOVERY FINALIZADO EXITOSAMENTE")
        logger.info("=" * 60)
        sys.exit(0)
    else:
        logger.error("\n" + "=" * 60)
        logger.error("TV RECOVERY FINALIZADO CON ERRORES - Ver logs y mails")
        logger.error("=" * 60)
        sys.exit(1)


def _obtener_fecha_fe_actual(td_ops: TeradataOps) -> int:
    """Fallback: obtiene FECHA_inicio_FE actual de Teradata, o calcula ayer si falla."""
    try:
        return td_ops.obtener_fecha_inicio_fe_actual()
    except Exception:
        ayer = datetime.today().date() - timedelta(days=1)
        yy = str(ayer.year)[2:]
        mm = str(ayer.month).zfill(2)
        dd = str(ayer.day).zfill(2)
        return int(f"1{yy}{mm}{dd}")


if __name__ == "__main__":
    main()
