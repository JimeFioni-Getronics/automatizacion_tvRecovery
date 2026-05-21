"""
tests/test_detector.py
Tests unitarios para el módulo de detección de fechas faltantes.
Usa mocks para simular la conexión a Teradata.
"""

import unittest
from unittest.mock import MagicMock, patch
from datetime import date, timedelta
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from modules.detector import Detector


def make_config():
    return {
        "recovery": {
            "umbral_registros": 6000000,
            "dias_deteccion": 20,
            "dias_short_recovery": 2
        },
        "tablas": {
            "destino_control": "AR_PROD_HUB_DIM_VW.F_TR_Consumos_TV_D",
            "calendario": "AR_PROD_HUB_DIM_VW.D_CALENDARIO"
        }
    }


class TestDetector(unittest.TestCase):

    def setUp(self):
        self.td_conn = MagicMock()
        self.cursor = MagicMock()
        self.td_conn.cursor.return_value = self.cursor
        self.config = make_config()
        self.detector = Detector(self.td_conn, self.config)

    def test_sin_fechas_faltantes(self):
        """Si la query no retorna filas, debe retornar lista vacía y tipo NONE."""
        self.cursor.fetchall.return_value = []
        fechas, tipo = self.detector.detectar_fechas_faltantes()
        self.assertEqual(fechas, [])
        self.assertEqual(tipo, "NONE")

    def test_fechas_faltantes_short(self):
        """Fechas de los últimos 2 días deben clasificarse como SHORT."""
        hoy = date.today()
        fecha_ayer = int((hoy - timedelta(days=1)).strftime("%Y%m%d"))
        self.cursor.fetchall.return_value = [(fecha_ayer, 1000000)]
        fechas, tipo = self.detector.detectar_fechas_faltantes()
        self.assertEqual(tipo, "SHORT")
        self.assertIn(fecha_ayer, fechas)

    def test_fechas_faltantes_long(self):
        """Fechas de más de 2 días deben clasificarse como LONG."""
        hoy = date.today()
        fecha_vieja = int((hoy - timedelta(days=10)).strftime("%Y%m%d"))
        self.cursor.fetchall.return_value = [(fecha_vieja, 500000)]
        fechas, tipo = self.detector.detectar_fechas_faltantes()
        self.assertEqual(tipo, "LONG")

    def test_calcular_fecha_inicio_fe(self):
        """Verifica el cálculo del formato 1YYMMDD."""
        # Fecha mínima: 20250629 → debe retornar 1250628
        resultado = self.detector.calcular_fecha_inicio_fe([20250629])
        self.assertEqual(resultado, 1250628)

    def test_calcular_fecha_inicio_fe_multiple(self):
        """Con múltiples fechas, toma la mínima."""
        resultado = self.detector.calcular_fecha_inicio_fe([20250629, 20250417, 20250510])
        self.assertEqual(resultado, 1250416)

    def test_construir_filtro_origen(self):
        """Verifica el formato del FILTRO_ORIGEN generado."""
        filtro = self.detector.construir_filtro_origen([20250417, 20250422, 20250423])
        self.assertEqual(filtro, "And Fecha in (20250417, 20250422, 20250423)")

    def test_clasificar_recovery_limite_exacto(self):
        """El límite de 2 días debe clasificarse como SHORT (inclusive)."""
        hoy = date.today()
        fecha_limite = int((hoy - timedelta(days=2)).strftime("%Y%m%d"))
        tipo = self.detector._clasificar_recovery([fecha_limite])
        self.assertEqual(tipo, "SHORT")

    def test_clasificar_recovery_un_dia_mas(self):
        """3 días de antigüedad debe clasificarse como LONG."""
        hoy = date.today()
        fecha = int((hoy - timedelta(days=3)).strftime("%Y%m%d"))
        tipo = self.detector._clasificar_recovery([fecha])
        self.assertEqual(tipo, "LONG")


class TestDetectorFormateo(unittest.TestCase):

    def setUp(self):
        self.td_conn = MagicMock()
        self.config = make_config()
        self.detector = Detector(self.td_conn, self.config)

    def test_formato_fechas_sql(self):
        """Verifica el formato de fechas para SQL IN."""
        resultado = self.detector.formatear_fechas_para_sql([20250101, 20250102])
        self.assertEqual(resultado, "20250101, 20250102")


if __name__ == "__main__":
    unittest.main()
