"""
tests/test_state_manager.py
Tests unitarios para el módulo de manejo de estado.
"""

import unittest
from unittest.mock import MagicMock, patch
import json
import os
import tempfile
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from modules.state_manager import StateManager, ESTADOS_REQUIEREN_ROLLBACK


def make_config():
    return {
        "tablas": {
            "recovery_log": "AR_PROD_SANDBOX.TV_RECOVERY_LOG"
        }
    }


class TestStateManager(unittest.TestCase):

    def setUp(self):
        self.td_conn = MagicMock()
        self.cursor = MagicMock()
        self.td_conn.cursor.return_value = self.cursor
        self.config = make_config()
        self.tmp_dir = tempfile.mkdtemp()
        self.sm = StateManager(self.td_conn, self.config, json_state_dir=self.tmp_dir)

    def tearDown(self):
        # Limpiar archivos JSON temporales
        for f in os.listdir(self.tmp_dir):
            os.remove(os.path.join(self.tmp_dir, f))
        os.rmdir(self.tmp_dir)

    def test_inicializar_crea_json(self):
        """Al inicializar, debe crear el archivo JSON de estado."""
        self.sm.inicializar([20250101], "LONG")
        self.assertTrue(os.path.exists(self.sm.json_path))

    def test_inicializar_escribe_estado_iniciado(self):
        """El estado inicial debe ser INICIADO."""
        self.sm.inicializar([20250101], "LONG")
        with open(self.sm.json_path) as f:
            data = json.load(f)
        self.assertEqual(data["estado"], "INICIADO")

    def test_avanzar_actualiza_estado(self):
        """avanzar() debe actualizar el estado actual."""
        self.sm.inicializar([20250101], "LONG")
        self.sm.avanzar("BACKUP_OK")
        self.assertEqual(self.sm.estado_actual, "BACKUP_OK")

    def test_avanzar_estado_invalido(self):
        """avanzar() debe lanzar ValueError con estado inválido."""
        self.sm.inicializar([20250101], "LONG")
        with self.assertRaises(ValueError):
            self.sm.avanzar("ESTADO_INVENTADO")

    def test_requiere_rollback_verdadero(self):
        """Estados críticos deben indicar que requieren rollback."""
        self.sm.inicializar([20250101], "LONG")
        self.sm.avanzar("PARAMETROS_MODIFICADOS")
        self.assertTrue(self.sm.requiere_rollback())

    def test_requiere_rollback_falso(self):
        """Estado BACKUP_OK no debe requerir rollback."""
        self.sm.inicializar([20250101], "LONG")
        self.sm.avanzar("BACKUP_OK")
        self.assertFalse(self.sm.requiere_rollback())

    def test_limpiar_json(self):
        """limpiar_json() debe eliminar el archivo JSON."""
        self.sm.inicializar([20250101], "LONG")
        self.assertTrue(os.path.exists(self.sm.json_path))
        self.sm.limpiar_json()
        self.assertFalse(os.path.exists(self.sm.json_path))

    def test_json_fallback_cuando_teradata_falla(self):
        """Aunque Teradata falle, el JSON debe escribirse igualmente."""
        # Simular error en Teradata
        self.td_conn.cursor.side_effect = Exception("Teradata no disponible")
        self.sm.inicializar([20250101], "LONG")
        # El JSON debe existir aunque Teradata haya fallado
        self.assertTrue(os.path.exists(self.sm.json_path))

    def test_estados_requieren_rollback_completo(self):
        """Verificar que todos los estados críticos están en el set."""
        estados_criticos = {
            "PARAMETROS_MODIFICADOS",
            "WRK_VACIADA",
            "CHECKPOINT_ACTUALIZADO",
            "JOB_LANZADO",
            "WRK_VALIDADA",
            "CADENA_EJECUTADA",
        }
        self.assertEqual(ESTADOS_REQUIEREN_ROLLBACK, estados_criticos)

    def test_execution_id_unico(self):
        """Cada instancia de StateManager debe tener un execution_id único."""
        sm2 = StateManager(self.td_conn, self.config, json_state_dir=self.tmp_dir)
        self.assertNotEqual(self.sm.execution_id, sm2.execution_id)


if __name__ == "__main__":
    unittest.main()
