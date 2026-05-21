"""
teradata_ops.py
Todas las operaciones SQL sobre Teradata involucradas en el proceso de recovery.
Cada función es independiente, loguea su acción y puede ser testeada de forma aislada.
"""

import logging
from typing import List, Optional
from datetime import datetime

logger = logging.getLogger(__name__)


class TeradataOps:
    def __init__(self, td_conn, config: dict):
        self.td_conn = td_conn
        self.config = config
        self.tabla_parametros = config["tablas"]["parametros"]
        self.tabla_log_ejecucion = config["tablas"]["log_ejecucion"]
        self.tabla_wrk = config["tablas"]["wrk_consumo"]
        self.tabla_bkp_parametros = config["tablas"]["backup_parametros"]
        self.tabla_bkp_log = config["tablas"]["backup_log_ejecucion"]
        self.proceso_id_log = config["procesos"]["proceso_id_log"]
        self.procesos_holdear = config["procesos"]["holdear"]
        self.transferencia_id_recovery = config["procesos"]["transferencia_id_recovery"]
        self.filtro_original = config["filtro_origen_original"]   # fallback si no hay backup
        self.agrupador_original = config["agrupador_cd_original"]
        self.agrupador_hold = config["agrupador_cd_hold"]

    def _ejecutar(self, query: str, descripcion: str):
        """Ejecuta una query DDL/DML con logging y manejo de errores."""
        cursor = self.td_conn.cursor()
        try:
            cursor.execute(query)
            self.td_conn.commit()
            logger.info(f"OK: {descripcion}")
        except Exception as e:
            try:
                self.td_conn.rollback()
            except Exception:
                pass
            logger.error(f"Error en '{descripcion}': {e}")
            raise
        finally:
            cursor.close()

    def _consultar(self, query: str) -> list:
        """Ejecuta una query SELECT y retorna los resultados."""
        cursor = self.td_conn.cursor()
        try:
            cursor.execute(query)
            return cursor.fetchall()
        finally:
            cursor.close()

    # ================================================================
    # BACKUPS (antes de modificar nada)
    # ================================================================

    def crear_backup_parametros(self, execution_id: str):
        """
        Crea una copia de seguridad de PARAMETROS_TRANSFERENCIA_GENERICA
        para los procesos que vamos a modificar.
        """
        tabla_bkp = f"{self.tabla_bkp_parametros}_{execution_id}"
        query = f"""
            CREATE MULTISET TABLE {tabla_bkp} AS (
                SELECT * FROM {self.tabla_parametros}
                WHERE Transferencia_ID IN ({self._ids_str(self.procesos_holdear + [self.transferencia_id_recovery])})
            ) WITH DATA
        """
        self._ejecutar(query, f"Backup PARAMETROS_TRANSFERENCIA_GENERICA -> {tabla_bkp}")
        return tabla_bkp

    def crear_backup_log_ejecucion(self, execution_id: str):
        """
        Crea una copia de seguridad de LOG_PROCESO_ULTIMA_EJECUCION
        para el proceso de F_TR_Consumos_TV_D.
        """
        tabla_bkp = f"{self.tabla_bkp_log}_{execution_id}"
        query = f"""
            CREATE MULTISET TABLE {tabla_bkp} AS (
                SELECT * FROM {self.tabla_log_ejecucion}
                WHERE PROCESO_ID = {self.proceso_id_log}
            ) WITH DATA
        """
        self._ejecutar(query, f"Backup LOG_PROCESO_ULTIMA_EJECUCION -> {tabla_bkp}")
        return tabla_bkp

    # ================================================================
    # MODIFICACIONES DE PARÁMETROS (Paso 1 del documento)
    # ================================================================

    def obtener_filtro_origen_actual(self) -> str:
        """
        Lee el FILTRO_ORIGEN actual del proceso de recovery desde Teradata.
        Se llama ANTES de modificarlo para poder restaurarlo en el rollback.
        """
        query = f"""
            SELECT FILTRO_ORIGEN
            FROM {self.tabla_parametros}
            WHERE Transferencia_ID = {self.transferencia_id_recovery}
        """
        rows = self._consultar(query)
        if not rows or rows[0][0] is None:
            raise ValueError(
                f"No se encontro FILTRO_ORIGEN para Transferencia_ID = {self.transferencia_id_recovery}"
            )
        valor = rows[0][0]
        logger.info(f"FILTRO_ORIGEN actual (pre-modificacion): {valor[:100]}")
        return valor

    def actualizar_filtro_origen(self, filtro: str):
        """
        Modifica el FILTRO_ORIGEN del proceso 99 para apuntar
        a las fechas específicas a reprocesar.
        """
        query = f"""
            UPDATE {self.tabla_parametros}
            SET FILTRO_ORIGEN = '{filtro}'
            WHERE Transferencia_ID = {self.transferencia_id_recovery}
        """
        self._ejecutar(query, f"Actualizar FILTRO_ORIGEN proceso {self.transferencia_id_recovery}: {filtro}")

    def holdear_procesos(self):
        """
        Cambia el AGRUPADOR_CD de los procesos auxiliares a HOLD
        para que el job los ignore durante el reproceso.
        """
        ids_str = self._ids_str(self.procesos_holdear)
        query = f"""
            UPDATE {self.tabla_parametros}
            SET AGRUPADOR_CD = '{self.agrupador_hold}'
            WHERE Transferencia_ID IN ({ids_str})
        """
        self._ejecutar(query, f"Holdear procesos {self.procesos_holdear}")

    def vaciar_wrk(self):
        """
        Vacía la tabla WRK de consumo TV para que solo contenga
        los datos de las fechas a reprocesar.
        """
        query = f"DELETE FROM {self.tabla_wrk}"
        self._ejecutar(query, f"Vaciar {self.tabla_wrk}")

    def poblar_wrk_mock(self, fechas: list):
        """
        Inserta filas dummy en WRK para simular el resultado del job HDP_GVP_D_QG.
        Solo para uso en entorno de simulacion (mock_mode=true).
        """
        for fecha in fechas:
            query = f"INSERT INTO {self.tabla_wrk} (fecha) VALUES ({fecha})"
            self._ejecutar(query, f"[MOCK] Poblar WRK fecha {fecha}")

    # ================================================================
    # CHECKPOINT DE FECHA (Paso 2 del documento)
    # ================================================================

    def obtener_fecha_inicio_fe_actual(self) -> int:
        """
        Obtiene el valor actual de FECHA_inicio_FE para guardarlo
        y poder restaurarlo en el rollback.
        """
        query = f"""
            SELECT FECHA_inicio_FE
            FROM {self.tabla_log_ejecucion}
            WHERE PROCESO_ID = {self.proceso_id_log}
        """
        rows = self._consultar(query)
        if not rows:
            raise ValueError(f"No se encontro PROCESO_ID = {self.proceso_id_log} en LOG_PROCESO_ULTIMA_EJECUCION")
        valor = rows[0][0]
        logger.info(f"FECHA_inicio_FE actual: {valor}")
        return valor

    def actualizar_fecha_inicio_fe(self, nueva_fecha: int):
        """
        Actualiza FECHA_inicio_FE al día anterior a la fecha mínima a reprocesar.
        Esto hace que el job "crea" que nunca procesó esas fechas.
        """
        query = f"""
            UPDATE {self.tabla_log_ejecucion}
            SET FECHA_inicio_FE = {nueva_fecha}
            WHERE PROCESO_ID = {self.proceso_id_log}
        """
        self._ejecutar(query, f"Actualizar FECHA_inicio_FE = {nueva_fecha} para PROCESO_ID = {self.proceso_id_log}")

    # ================================================================
    # VALIDACIONES
    # ================================================================

    def validar_wrk(self, fechas_esperadas: List[int]) -> bool:
        """
        Verifica que la tabla WRK contenga datos para todas las fechas esperadas.
        Retorna True si todas las fechas tienen datos, False si alguna falta.
        """
        query = f"""
            SELECT Fecha, COUNT(*) AS total
            FROM {self.tabla_wrk}
            GROUP BY Fecha
            ORDER BY Fecha
        """
        rows = self._consultar(query)
        fechas_en_wrk = {row[0] for row in rows}
        fechas_esperadas_set = set(fechas_esperadas)

        fechas_faltantes = fechas_esperadas_set - fechas_en_wrk
        if fechas_faltantes:
            logger.warning(f"Fechas faltantes en WRK después del job: {sorted(fechas_faltantes)}")
            for row in rows:
                logger.info(f"  WRK - Fecha {row[0]}: {row[1]:,} registros")
            return False

        logger.info("Validacion WRK OK. Todas las fechas esperadas están presentes:")
        for row in rows:
            logger.info(f"  WRK - Fecha {row[0]}: {row[1]:,} registros")
        return True

    def validar_parametros_modificados(self) -> bool:
        """
        Verifica que los cambios de parámetros se aplicaron correctamente.
        Útil para confirmar antes de lanzar el job.
        """
        # Verificar AGRUPADOR_CD de procesos holdeados
        ids_str = self._ids_str(self.procesos_holdear)
        query = f"""
            SELECT Transferencia_ID, AGRUPADOR_CD
            FROM {self.tabla_parametros}
            WHERE Transferencia_ID IN ({ids_str})
        """
        rows = self._consultar(query)
        todos_holdeados = all(row[1] == self.agrupador_hold for row in rows)
        if not todos_holdeados:
            logger.error(f"No todos los procesos están holdeados: {rows}")
            return False

        # Verificar FILTRO_ORIGEN del proceso 99
        query2 = f"""
            SELECT FILTRO_ORIGEN
            FROM {self.tabla_parametros}
            WHERE Transferencia_ID = {self.transferencia_id_recovery}
        """
        rows2 = self._consultar(query2)
        if not rows2 or "in (" not in rows2[0][0].lower():
            logger.error(f"FILTRO_ORIGEN no parece estar correctamente actualizado: {rows2}")
            return False

        logger.info("Validacion de parámetros modificados OK")
        return True

    # ================================================================
    # ROLLBACK (Paso 5 del documento)
    # ================================================================

    def rollback_filtro_origen(self, filtro_original: Optional[str] = None):
        """
        Restaura el FILTRO_ORIGEN original del proceso 99.
        Usa el valor pasado como parámetro; si no se pasa, usa el de config (fallback).
        """
        valor = filtro_original if filtro_original is not None else self.filtro_original
        query = f"""
            UPDATE {self.tabla_parametros}
            SET FILTRO_ORIGEN = '{valor}'
            WHERE Transferencia_ID = {self.transferencia_id_recovery}
        """
        self._ejecutar(query, f"Rollback FILTRO_ORIGEN proceso {self.transferencia_id_recovery}")

    def rollback_agrupador_cd(self):
        """Restaura el AGRUPADOR_CD original de los procesos holdeados."""
        ids_str = self._ids_str(self.procesos_holdear)
        query = f"""
            UPDATE {self.tabla_parametros}
            SET AGRUPADOR_CD = '{self.agrupador_original}'
            WHERE Transferencia_ID IN ({ids_str})
        """
        self._ejecutar(query, f"Rollback AGRUPADOR_CD procesos {self.procesos_holdear}")

    def rollback_fecha_inicio_fe(self, fecha_original: int):
        """
        Restaura FECHA_inicio_FE al valor que tenía antes del reproceso.
        IMPORTANTE: el valor correcto depende de si se ejecuta antes o después
        de la carga diaria. Esta lógica se maneja en long_recovery.py.
        """
        query = f"""
            UPDATE {self.tabla_log_ejecucion}
            SET FECHA_inicio_FE = {fecha_original}
            WHERE PROCESO_ID = {self.proceso_id_log}
        """
        self._ejecutar(query, f"Rollback FECHA_inicio_FE = {fecha_original}")

    def ejecutar_rollback_completo(self, fecha_inicio_fe_original: int,
                                   filtro_origen_original: Optional[str] = None):
        """
        Ejecuta el rollback completo en el orden correcto.
        Se llama ante cualquier falla para dejar Teradata como estaba.
        Intenta cada paso de forma independiente para maximizar la recuperación
        incluso si algún paso individual falla.

        Args:
            fecha_inicio_fe_original: Valor real de FECHA_inicio_FE antes del recovery.
            filtro_origen_original: FILTRO_ORIGEN real capturado antes de modificar.
                                    Si es None, usa el valor de config como fallback.
        """
        logger.warning("=== INICIANDO ROLLBACK COMPLETO ===")
        if filtro_origen_original is None:
            logger.warning("filtro_origen_original no disponible, usando valor de config como fallback")
        errores = []

        pasos = [
            (self.rollback_filtro_origen, [filtro_origen_original], "Rollback FILTRO_ORIGEN"),
            (self.rollback_agrupador_cd, [], "Rollback AGRUPADOR_CD"),
            (self.vaciar_wrk, [], "Vaciar WRK"),
            (self.rollback_fecha_inicio_fe, [fecha_inicio_fe_original], "Rollback FECHA_inicio_FE"),
        ]

        for func, args, desc in pasos:
            try:
                func(*args)
            except Exception as e:
                error_msg = f"Error en rollback paso '{desc}': {e}"
                logger.error(error_msg)
                errores.append(error_msg)

        if errores:
            logger.error(f"Rollback completado con {len(errores)} errores: {errores}")
            return False
        else:
            logger.warning("=== ROLLBACK COMPLETO EXITOSO ===")
            return True

    # ================================================================
    # HELPERS
    # ================================================================

    def _ids_str(self, ids: list) -> str:
        return ", ".join(str(i) for i in ids)

    def verificar_tabla_existe(self, nombre_tabla: str) -> bool:
        """Verifica si una tabla existe en Teradata."""
        partes = nombre_tabla.split(".")
        db = partes[0] if len(partes) > 1 else ""
        tabla = partes[-1]
        query = f"""
            SELECT COUNT(*) FROM DBC.TablesV
            WHERE DatabaseName = '{db}' AND TableName = '{tabla}'
        """
        try:
            rows = self._consultar(query)
            return rows[0][0] > 0
        except Exception:
            return False
