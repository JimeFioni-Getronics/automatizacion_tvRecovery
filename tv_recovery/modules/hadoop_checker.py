"""
hadoop_checker.py
Verifica si los datos de las fechas faltantes están disponibles en las tablas fuente de Hadoop/Hive.
"""

import logging
from typing import List, Dict

logger = logging.getLogger(__name__)


class HadoopChecker:
    def __init__(self, hive_conn, config: dict):
        self.hive_conn = hive_conn
        self.tablas_fuente = config["hadoop_tablas_fuente"]

    def verificar_fechas_disponibles(self, fechas: List[int]) -> Dict[str, List[int]]:
        """
        Verifica qué fechas están disponibles en cada tabla fuente de Hadoop.

        Args:
            fechas: Lista de fechas a verificar en formato YYYYMMDD

        Returns:
            Dict con tabla -> lista de fechas disponibles
            Ejemplo: {"trafico.gvp_iptv_calicux": [20250417, 20250422]}
        """
        resultado = {}
        for tabla in self.tablas_fuente:
            fechas_disponibles = self._consultar_fechas_en_tabla(tabla, fechas)
            resultado[tabla] = fechas_disponibles
            logger.info(f"Hadoop {tabla}: {len(fechas_disponibles)}/{len(fechas)} fechas disponibles")

        return resultado

    def todas_las_fechas_disponibles(self, fechas: List[int]) -> bool:
        """
        Retorna True si TODAS las fechas están disponibles en AL MENOS UNA tabla fuente.
        Esto indica que los datos llegaron a Hadoop y el problema es solo de transferencia.
        """
        disponibilidad = self.verificar_fechas_disponibles(fechas)

        fechas_set = set(fechas)
        for tabla, fechas_disponibles in disponibilidad.items():
            if fechas_set.issubset(set(fechas_disponibles)):
                logger.info(f"Todas las fechas disponibles en {tabla}")
                return True

        logger.warning("No todas las fechas están disponibles en Hadoop")
        return False

    def _consultar_fechas_en_tabla(self, tabla: str, fechas: List[int]) -> List[int]:
        """Consulta qué fechas de la lista están presentes en una tabla de Hive."""
        fechas_str = ", ".join(str(f) for f in fechas)
        query = f"""
            SELECT day, COUNT(*) as total
            FROM {tabla}
            WHERE day IN ({fechas_str})
            GROUP BY day
            ORDER BY day
        """
        cursor = self.hive_conn.cursor()
        try:
            cursor.execute(query)
            rows = cursor.fetchall()
            return [row[0] for row in rows if len(row) >= 2 and row[1] > 0]
        except Exception as e:
            logger.error(f"Error al consultar {tabla}: {e}")
            return []
        finally:
            cursor.close()
