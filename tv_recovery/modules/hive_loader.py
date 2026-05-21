"""
hive_loader.py
Carga archivos descargados del SFTP en las tablas correspondientes de Hive.
"""

import logging
import os
from typing import Dict, List

logger = logging.getLogger(__name__)


class HiveLoader:
    def __init__(self, hive_conn, config: dict):
        self.hive_conn = hive_conn
        self.database = config["hive"]["database"]

    def cargar_archivos(self, archivos_locales: Dict[int, List[str]]) -> bool:
        """
        Carga los archivos descargados en Hive.
        Falla en el primer error (fail-fast): no tiene sentido continuar
        cargando otras fechas si una fallo, ya que el estado parcial
        dificulta determinar qué fechas están realmente disponibles.

        Args:
            archivos_locales: Dict con fecha -> lista de rutas locales

        Returns:
            True si todos los archivos se cargaron exitosamente.

        Raises:
            RuntimeError: Si falla la carga de cualquier archivo.
        """
        for fecha, archivos in archivos_locales.items():
            for archivo in archivos:
                exito, error = self._cargar_archivo(archivo, fecha)
                if not exito:
                    raise RuntimeError(
                        f"Error al cargar archivo en Hive (fecha {fecha}, archivo {os.path.basename(archivo)}): {error}"
                    )
        return True

    def _cargar_archivo(self, ruta_local: str, fecha: int):
        """
        Carga un archivo individual en Hive usando LOAD DATA.

        Returns:
            (True, None) si exitoso, (False, str_error) si fallo.
        """
        tabla = self._determinar_tabla_destino(ruta_local)
        if not tabla:
            msg = f"No se pudo determinar la tabla destino para: {ruta_local}"
            logger.error(msg)
            return False, msg

        query = f"""
            LOAD DATA LOCAL INPATH '{ruta_local}'
            INTO TABLE {self.database}.{tabla}
            PARTITION (day={fecha})
        """
        cursor = self.hive_conn.cursor()
        try:
            cursor.execute(query)
            logger.info(f"Cargado en Hive: {ruta_local} -> {self.database}.{tabla} partition day={fecha}")
            return True, None
        except Exception as e:
            msg = str(e)
            logger.error(f"Error al cargar {ruta_local} en Hive: {msg}")
            return False, msg
        finally:
            cursor.close()

    def _determinar_tabla_destino(self, nombre_archivo: str) -> str:
        """
        Determina la tabla de Hive destino basandose en el nombre del archivo.
        Ajustar segun la convencion de nombres de archivos del SFTP.
        """
        nombre = os.path.basename(nombre_archivo).upper()
        if "CALICUX" in nombre:
            return "gvp_iptv_calicux"
        elif "YOUBORA" in nombre:
            return "gvp_ott_youbora"
        elif "IPTV_USER" in nombre:
            return "gvp_iptv_users"
        elif "OTT_USER" in nombre:
            return "gvp_ott_users"
        else:
            logger.warning(f"No se reconoce el tipo de archivo: {nombre_archivo}")
            return None
