"""
detector.py
Detecta fechas con registros insuficientes en F_TR_Consumos_TV_D.
Retorna la lista de fechas faltantes y clasifica si aplica short o long recovery.
"""

import logging
from datetime import datetime, date, timedelta
from typing import List, Tuple

logger = logging.getLogger(__name__)


def calcular_fecha_inicio_fe(fechas_faltantes: List[int]) -> int:
    """
    Calcula el valor de FECHA_inicio_FE para LOG_PROCESO_ULTIMA_EJECUCION.
    Debe ser el dia anterior a la fecha minima a reprocesar, en formato 1YYMMDD.

    Ejemplo: si la fecha minima es 20250629, retorna 1250628.
    Caso borde: 20251231 -> 1260101 (cruce de año).

    Raises:
        ValueError: Si alguna fecha no tiene formato YYYYMMDD valido o no existe en el calendario.
    """
    fecha_min = min(fechas_faltantes)
    fecha_str = str(fecha_min)
    if len(fecha_str) != 8 or not fecha_str.isdigit():
        raise ValueError(f"Fecha con formato invalido (se esperaba YYYYMMDD): {fecha_min}")
    try:
        fecha_dt = datetime.strptime(fecha_str, "%Y%m%d").date()
    except ValueError:
        raise ValueError(f"Fecha inexistente en el calendario: {fecha_min}")

    dia_anterior = fecha_dt - timedelta(days=1)
    yy = str(dia_anterior.year)[2:]
    mm = str(dia_anterior.month).zfill(2)
    dd = str(dia_anterior.day).zfill(2)
    fecha_fe = int(f"1{yy}{mm}{dd}")
    logger.info(f"FECHA_inicio_FE calculado: {fecha_fe} (dia anterior a {fecha_min})")
    return fecha_fe


class Detector:
    def __init__(self, td_conn, config: dict):
        self.td_conn = td_conn
        self.umbral = config["recovery"]["umbral_registros"]
        self.dias_deteccion = config["recovery"]["dias_deteccion"]
        self.dias_short_recovery = config["recovery"]["dias_short_recovery"]
        self.tabla_destino = config["tablas"]["destino_control"]
        self.tabla_calendario = config["tablas"]["calendario"]

    def detectar_fechas_faltantes(self) -> Tuple[List[int], str]:
        """
        Consulta Teradata y retorna las fechas con menos registros que el umbral.

        Returns:
            Tuple con:
                - Lista de fechas faltantes en formato YYYYMMDD (int)
                - Tipo de recovery: 'SHORT', 'LONG' o 'NONE'
        """
        logger.info(
            f"Iniciando deteccion de fechas faltantes "
            f"(ultimos {self.dias_deteccion} dias, umbral: {self.umbral:,})"
        )

        query = f"""
            SELECT
                d.fecha_id,
                COUNT(f.Fecha_Inicio_Consumo_TV_ID) AS cant
            FROM {self.tabla_calendario} D
            LEFT JOIN {self.tabla_destino} f
                ON f.Fecha_Inicio_Consumo_TV_ID = d.fecha_id
            WHERE d.fecha_id BETWEEN CURRENT_DATE - {self.dias_deteccion} AND CURRENT_DATE - 2
            GROUP BY d.fecha_id
            HAVING COUNT(f.Fecha_Inicio_Consumo_TV_ID) < {self.umbral}
            ORDER BY d.fecha_id
        """

        cursor = self.td_conn.cursor()
        try:
            cursor.execute(query)
            rows = cursor.fetchall()
        except Exception as e:
            logger.error(f"Error al consultar fechas faltantes en Teradata: {e}")
            raise
        finally:
            cursor.close()

        if not rows:
            logger.info("No se detectaron fechas faltantes. Todo OK.")
            return [], "NONE"

        fechas_faltantes = [row[0] for row in rows]
        logger.warning(f"Fechas faltantes detectadas: {fechas_faltantes}")
        for row in rows:
            logger.info(f"  Fecha {row[0]}: {row[1]:,} registros (umbral: {self.umbral:,})")

        tipo_recovery = self._clasificar_recovery(fechas_faltantes)
        logger.info(f"Tipo de recovery determinado: {tipo_recovery}")

        return fechas_faltantes, tipo_recovery

    def _clasificar_recovery(self, fechas_faltantes: List[int]) -> str:
        """
        Clasifica si el recovery es SHORT (<=2 dias) o LONG (>2 dias).
        La clasificacion se basa en la fecha mas antigua a reprocesar.

        SHORT: todas las fechas estan dentro de los ultimos 2 dias.
        LONG: alguna fecha tiene mas de 2 dias de antiguedad.
        """
        hoy = date.today()
        limite_short = int((hoy - timedelta(days=self.dias_short_recovery)).strftime("%Y%m%d"))
        fecha_mas_antigua = min(fechas_faltantes)
        return "SHORT" if fecha_mas_antigua >= limite_short else "LONG"

    def formatear_fechas_para_sql(self, fechas: List[int]) -> str:
        """
        Formatea la lista de fechas para usar en un IN de SQL.
        Ejemplo: [20250417, 20250422] -> "20250417, 20250422"
        """
        return ", ".join(str(f) for f in fechas)

    def construir_filtro_origen(self, fechas_faltantes: List[int]) -> str:
        """
        Construye el FILTRO_ORIGEN para PARAMETROS_TRANSFERENCIA_GENERICA.
        Formato: "And Fecha in (20250417, 20250422, 20250423)"
        """
        fechas_str = ", ".join(str(f) for f in fechas_faltantes)
        filtro = f"And Fecha in ({fechas_str})"
        logger.info(f"FILTRO_ORIGEN construido: {filtro}")
        return filtro

    # Mantenemos el metodo de instancia como alias del modulo-level para compatibilidad
    def calcular_fecha_inicio_fe(self, fechas_faltantes: List[int]) -> int:
        return calcular_fecha_inicio_fe(fechas_faltantes)
