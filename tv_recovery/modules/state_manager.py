"""
state_manager.py
Manejo de estado del proceso de recovery.
Escribe simultáneamente en Teradata y en archivo JSON local como fallback.
Al iniciar, detecta ejecuciones previas incompletas y ejecuta rollback si es necesario.
"""

import json
import os
import re
import tempfile
import uuid
import logging
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)

# Estados posibles del proceso, en orden
ESTADOS = [
    "INICIADO",
    "BACKUP_OK",
    "PARAMETROS_MODIFICADOS",
    "WRK_VACIADA",
    "CHECKPOINT_ACTUALIZADO",
    "JOB_LANZADO",
    "WRK_VALIDADA",
    "CADENA_EJECUTADA",
    "ROLLBACK_OK",
    "FINALIZADO",
    "ERROR_CON_ROLLBACK_OK",
    "ERROR_SIN_ROLLBACK",   # Estado critico: requiere intervencion manual
]

# Estados que indican que los parámetros de Teradata fueron modificados
# y por lo tanto requieren rollback si se encuentran incompletos
ESTADOS_REQUIEREN_ROLLBACK = {
    "PARAMETROS_MODIFICADOS",
    "WRK_VACIADA",
    "CHECKPOINT_ACTUALIZADO",
    "JOB_LANZADO",
    "WRK_VALIDADA",
    "CADENA_EJECUTADA",
}

_EXECUTION_ID_RE = re.compile(r'^[0-9A-F]{8}$')


class StateManager:
    """
    Gestiona el estado de una ejecucion de recovery.
    Garantiza que ante cualquier falla se pueda determinar
    si es necesario hacer rollback de los parámetros de Teradata.
    """

    def __init__(self, td_conn, config: dict, json_state_dir: str = "/tmp/tv_recovery/state"):
        """
        Args:
            td_conn: Conexion activa a Teradata
            config: Configuracion del proyecto (config.yaml)
            json_state_dir: Directorio donde se guardan los archivos JSON de estado
        """
        self.td_conn = td_conn
        self.config = config
        self.json_state_dir = json_state_dir
        self.execution_id = str(uuid.uuid4())[:8].upper()
        self.tabla_log = config["tablas"]["recovery_log"]
        self.estado_actual = None
        self.fechas_faltantes = []
        self.tipo_recovery = None
        self._datos_extra = {}   # datos adicionales guardados solo en JSON

        os.makedirs(json_state_dir, exist_ok=True)

    @property
    def json_path(self) -> str:
        return os.path.join(self.json_state_dir, f"state_{self.execution_id}.json")

    def inicializar(self, fechas_faltantes: list, tipo_recovery: str):
        """
        Registra el inicio de una nueva ejecucion de recovery.
        Args:
            fechas_faltantes: Lista de fechas con datos insuficientes (formato YYYYMMDD)
            tipo_recovery: 'SHORT' o 'LONG'
        """
        self.fechas_faltantes = fechas_faltantes
        self.tipo_recovery = tipo_recovery
        self._escribir_estado("INICIADO", f"Fechas a reprocesar: {fechas_faltantes}")
        logger.info(f"[{self.execution_id}] Recovery iniciado | Tipo: {tipo_recovery} | Fechas: {fechas_faltantes}")

    def avanzar(self, nuevo_estado: str, detalle: str = ""):
        """
        Avanza al siguiente estado del proceso.
        Args:
            nuevo_estado: Nombre del nuevo estado (debe estar en ESTADOS)
            detalle: Informacion adicional para el log
        """
        if nuevo_estado not in ESTADOS:
            raise ValueError(f"Estado invalido: {nuevo_estado}. Estados validos: {ESTADOS}")
        self._escribir_estado(nuevo_estado, detalle)
        self.estado_actual = nuevo_estado
        logger.info(f"[{self.execution_id}] Estado: {nuevo_estado} | {detalle}")

    def guardar_dato_extra(self, key: str, value):
        """
        Guarda un dato adicional en el JSON de estado (no en Teradata).
        Util para almacenar valores que se necesitan para un rollback posterior,
        como fecha_inicio_fe_original o filtro_origen_original.
        """
        self._datos_extra[key] = value
        self._escribir_json_estado(self.estado_actual or "INICIADO", "")

    def requiere_rollback(self) -> bool:
        """
        Determina si el estado actual requiere ejecutar rollback
        antes de cualquier otra acción.
        """
        return self.estado_actual in ESTADOS_REQUIEREN_ROLLBACK

    def verificar_ejecucion_previa(self) -> Optional[dict]:
        """
        Verifica si existe una ejecucion previa incompleta que requiera rollback.
        Primero busca en Teradata, luego en archivos JSON locales como fallback.
        Returns:
            Dict con info de la ejecucion previa si existe y requiere rollback, None si no.
        """
        teradata_ok = False

        # Intentar primero desde Teradata
        try:
            estado_previo = self._buscar_estado_incompleto_teradata()
            teradata_ok = True
            if estado_previo:
                logger.warning(
                    f"[{self.execution_id}] Ejecucion previa incompleta encontrada en Teradata: {estado_previo}"
                )
                return estado_previo
        except Exception as e:
            logger.error(
                f"No se pudo consultar Teradata para estado previo: {e}. "
                "Buscando en JSON de fallback..."
            )

        # Fallback: buscar en archivos JSON locales
        estado_json = self._buscar_estado_incompleto_json()

        if estado_json:
            return estado_json

        if not teradata_ok:
            # No pudimos verificar Teradata Y el JSON tampoco tiene estado pendiente.
            # Advertencia prominente: no podemos garantizar que no haya un estado inconsistente.
            logger.warning(
                "ATENCION: Teradata no estaba disponible para verificar estado previo "
                "y no se encontro JSON de estado. Continuando sin garantia de estado limpio."
            )

        return None

    def _buscar_estado_incompleto_teradata(self) -> Optional[dict]:
        """Busca en Teradata si hay una ejecucion previa que requiera rollback."""
        estados_criticos = "', '".join(ESTADOS_REQUIEREN_ROLLBACK)
        query = f"""
            SELECT TOP 1
                EXECUTION_ID,
                ESTADO,
                FECHAS_FALTANTES,
                TIPO_RECOVERY,
                FECHA_EJECUCION
            FROM {self.tabla_log}
            WHERE ESTADO IN ('{estados_criticos}')
            ORDER BY FECHA_EJECUCION DESC
        """
        cursor = self.td_conn.cursor()
        try:
            cursor.execute(query)
            row = cursor.fetchone()
        finally:
            cursor.close()

        if row:
            return {
                "execution_id": row[0],
                "estado": row[1],
                "fechas_faltantes": row[2],
                "tipo_recovery": row[3],
                "fecha_ejecucion": str(row[4])
            }
        return None

    def _buscar_estado_incompleto_json(self) -> Optional[dict]:
        """Busca en archivos JSON locales si hay una ejecucion previa incompleta."""
        for archivo in os.listdir(self.json_state_dir):
            if not archivo.startswith("state_") or not archivo.endswith(".json"):
                continue
            path = os.path.join(self.json_state_dir, archivo)
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if data.get("estado") in ESTADOS_REQUIEREN_ROLLBACK:
                    logger.warning(f"Ejecucion previa incompleta encontrada en JSON: {path}")
                    return data
            except Exception as e:
                logger.warning(f"No se pudo leer archivo de estado {path}: {e}")
        return None

    def marcar_ejecucion_previa_resuelta(self, execution_id_previo: str):
        """
        Marca una ejecucion previa como resuelta luego de ejecutar el rollback.
        """
        # Validar formato antes de interpolar en SQL
        if not _EXECUTION_ID_RE.match(execution_id_previo):
            logger.error(f"execution_id_previo con formato invalido: {execution_id_previo!r}")
            return

        try:
            estados_str = "', '".join(ESTADOS_REQUIEREN_ROLLBACK)
            query = f"""
                UPDATE {self.tabla_log}
                SET ESTADO = 'ROLLBACK_FORZADO',
                    DETALLE = 'Rollback ejecutado por nueva ejecucion {self.execution_id}'
                WHERE EXECUTION_ID = '{execution_id_previo}'
                AND ESTADO IN ('{estados_str}')
            """
            cursor = self.td_conn.cursor()
            try:
                cursor.execute(query)
                self.td_conn.commit()
            except Exception:
                try:
                    self.td_conn.rollback()
                except Exception:
                    pass
                raise
            finally:
                cursor.close()
        except Exception as e:
            logger.error(f"No se pudo marcar ejecucion previa como resuelta en Teradata: {e}")

        # Limpiar JSON correspondiente
        json_previo = os.path.join(self.json_state_dir, f"state_{execution_id_previo}.json")
        if os.path.exists(json_previo):
            try:
                with open(json_previo, "r", encoding="utf-8") as f:
                    data = json.load(f)
                data["estado"] = "ROLLBACK_FORZADO"
                _atomic_json_write(json_previo, data)
            except Exception as e:
                logger.warning(f"No se pudo actualizar JSON previo: {e}")

    def _escribir_estado(self, estado: str, detalle: str = ""):
        """Escribe el estado actual en Teradata y en JSON de forma simultanea."""
        fechas_str = ",".join(str(f) for f in self.fechas_faltantes)

        # --- Escribir en Teradata ---
        try:
            query = f"""
                INSERT INTO {self.tabla_log}
                (EXECUTION_ID, FECHA_EJECUCION, ESTADO, FECHAS_FALTANTES, DETALLE, TIPO_RECOVERY)
                VALUES (
                    '{self.execution_id}',
                    CURRENT_TIMESTAMP,
                    '{estado}',
                    '{fechas_str[:500]}',
                    '{detalle[:2000].replace("'", "''")}',
                    '{self.tipo_recovery or "UNKNOWN"}'
                )
            """
            cursor = self.td_conn.cursor()
            try:
                cursor.execute(query)
                self.td_conn.commit()
            except Exception:
                try:
                    self.td_conn.rollback()
                except Exception:
                    pass
                raise
            finally:
                cursor.close()
        except Exception as e:
            logger.error(f"No se pudo escribir estado en Teradata: {e}. Usando JSON como fallback.")

        # --- Escribir en JSON (siempre, independientemente de Teradata) ---
        self._escribir_json_estado(estado, detalle)

    def _escribir_json_estado(self, estado: str, detalle: str):
        """Escribe el estado en el archivo JSON de forma atomica."""
        try:
            state_data = {
                "execution_id": self.execution_id,
                "timestamp": datetime.now().isoformat(),
                "estado": estado,
                "fechas_faltantes": self.fechas_faltantes,
                "tipo_recovery": self.tipo_recovery,
                "detalle": detalle,
            }
            # Incluir datos extra (fecha_inicio_fe_original, filtro_origen_original, etc.)
            state_data.update(self._datos_extra)
            _atomic_json_write(self.json_path, state_data)
        except Exception as e:
            logger.error(f"No se pudo escribir estado en JSON: {e}")

    def limpiar_json(self):
        """Elimina el archivo JSON de estado al finalizar exitosamente."""
        if os.path.exists(self.json_path):
            try:
                os.remove(self.json_path)
            except Exception as e:
                logger.warning(f"No se pudo eliminar JSON de estado: {e}")


def _atomic_json_write(path: str, data: dict):
    """
    Escribe un dict como JSON en 'path' de forma atomica:
    escribe en un archivo temporal y luego hace rename.
    Evita JSON truncado si el proceso muere durante la escritura.
    """
    dir_ = os.path.dirname(path) or "."
    fd, tmp_path = tempfile.mkstemp(dir=dir_, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except Exception:
            pass
        raise
