"""
tests/test_teradata_ops.py
Tests unitarios para las operaciones SQL sobre Teradata.
"""

import unittest
from unittest.mock import MagicMock, call
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from modules.teradata_ops import TeradataOps


def make_config():
    return {
        "tablas": {
            "parametros": "AR_PROD_HUB_DATA.PARAMETROS_TRANSFERENCIA_GENERICA",
            "log_ejecucion": "AR_PROD_HUB_LOG.LOG_PROCESO_ULTIMA_EJECUCION",
            "wrk_consumo": "AR_PROD_HUB_WORK.GVP_CONSUMO_TV_WRK",
            "backup_parametros": "AR_PROD_SANDBOX.PARAMETROS_TRANSFERENCIA_GENERICA_BKP",
            "backup_log_ejecucion": "AR_PROD_SANDBOX.LOG_PROCESO_ULTIMA_EJECUCION_BKP",
        },
        "procesos": {
            "proceso_id_log": 291486,
            "holdear": [100, 101, 102, 103, 104, 51, 50],
            "transferencia_id_recovery": 99,
        },
        "filtro_origen_original": "And Fecha between (Current_Date - 2) / 1 + 19000000 AND (Current_Date - 1) / 1 + 19000000",
        "agrupador_cd_original": "HDP_GVP_D_QG",
        "agrupador_cd_hold": "HDP_GVP_D_QG_HOLD",
    }


class TestTeradataOps(unittest.TestCase):

    def setUp(self):
        self.td_conn = MagicMock()
        self.cursor = MagicMock()
        self.td_conn.cursor.return_value = self.cursor
        self.config = make_config()
        self.ops = TeradataOps(self.td_conn, self.config)

    def test_holdear_procesos_ejecuta_update(self):
        """holdear_procesos() debe ejecutar un UPDATE con AGRUPADOR_CD = HOLD."""
        self.ops.holdear_procesos()
        query_ejecutada = self.cursor.execute.call_args[0][0]
        self.assertIn("HDP_GVP_D_QG_HOLD", query_ejecutada)
        self.assertIn("100", query_ejecutada)
        self.assertIn("51", query_ejecutada)

    def test_vaciar_wrk_ejecuta_delete(self):
        """vaciar_wrk() debe ejecutar un DELETE sobre la tabla WRK."""
        self.ops.vaciar_wrk()
        query_ejecutada = self.cursor.execute.call_args[0][0]
        self.assertIn("DELETE", query_ejecutada.upper())
        self.assertIn("GVP_CONSUMO_TV_WRK", query_ejecutada)

    def test_actualizar_filtro_origen(self):
        """actualizar_filtro_origen() debe hacer UPDATE con el filtro correcto."""
        filtro = "And Fecha in (20250417, 20250422)"
        self.ops.actualizar_filtro_origen(filtro)
        query_ejecutada = self.cursor.execute.call_args[0][0]
        self.assertIn(filtro, query_ejecutada)
        self.assertIn("Transferencia_ID = 99", query_ejecutada)

    def test_rollback_filtro_origen_restaura_original(self):
        """rollback_filtro_origen() debe restaurar el valor original."""
        self.ops.rollback_filtro_origen()
        query_ejecutada = self.cursor.execute.call_args[0][0]
        self.assertIn("Current_Date - 2", query_ejecutada)
        self.assertIn("Current_Date - 1", query_ejecutada)

    def test_rollback_agrupador_cd_restaura_original(self):
        """rollback_agrupador_cd() debe restaurar HDP_GVP_D_QG (sin HOLD)."""
        self.ops.rollback_agrupador_cd()
        query_ejecutada = self.cursor.execute.call_args[0][0]
        self.assertIn("'HDP_GVP_D_QG'", query_ejecutada)
        self.assertNotIn("HOLD", query_ejecutada)

    def test_obtener_fecha_inicio_fe(self):
        """obtener_fecha_inicio_fe_actual() debe retornar el valor de la query."""
        self.cursor.fetchall.return_value = [(1250628,)]
        resultado = self.ops.obtener_fecha_inicio_fe_actual()
        self.assertEqual(resultado, 1250628)

    def test_obtener_fecha_inicio_fe_sin_resultado(self):
        """Debe lanzar ValueError si no se encuentra el PROCESO_ID."""
        self.cursor.fetchall.return_value = []
        with self.assertRaises(ValueError):
            self.ops.obtener_fecha_inicio_fe_actual()

    def test_validar_wrk_ok(self):
        """validar_wrk() retorna True si todas las fechas están presentes."""
        self.cursor.fetchall.return_value = [
            (20250417, 7000000),
            (20250422, 8000000),
        ]
        resultado = self.ops.validar_wrk([20250417, 20250422])
        self.assertTrue(resultado)

    def test_validar_wrk_fecha_faltante(self):
        """validar_wrk() retorna False si falta alguna fecha."""
        self.cursor.fetchall.return_value = [(20250417, 7000000)]
        resultado = self.ops.validar_wrk([20250417, 20250422])
        self.assertFalse(resultado)

    def test_rollback_completo_ejecuta_todos_los_pasos(self):
        """ejecutar_rollback_completo() debe ejecutar los 4 pasos en orden."""
        self.ops.ejecutar_rollback_completo(1250628)
        # Verificar que se ejecutaron 4 queries (filtro, agrupador, delete, fecha_fe)
        self.assertEqual(self.cursor.execute.call_count, 4)

    def test_rollback_completo_continua_si_un_paso_falla(self):
        """Si un paso del rollback falla, debe continuar con los demás."""
        # El primer execute falla, los demás tienen que continuar
        self.cursor.execute.side_effect = [
            Exception("Error en paso 1"),
            None, None, None
        ]
        # No debe lanzar excepción, debe retornar False
        resultado = self.ops.ejecutar_rollback_completo(1250628)
        self.assertFalse(resultado)
        # Los otros 3 pasos deben haberse intentado igual
        self.assertEqual(self.cursor.execute.call_count, 4)


if __name__ == "__main__":
    unittest.main()
