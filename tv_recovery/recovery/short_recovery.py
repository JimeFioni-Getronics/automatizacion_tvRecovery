"""
short_recovery.py
Flujo de recovery corto (<= 2 días).
Simplemente relanza HDP_GVP_D_QG directamente sin modificar parámetros.
Los datos ya están en Hadoop y la ventana del job los puede alcanzar.
"""

import logging
import time
from typing import List

from modules.state_manager import StateManager
from modules.controlm_client import ControlMClient
from modules.notifier import Notifier

logger = logging.getLogger(__name__)


class ShortRecovery:
    def __init__(self, controlm: ControlMClient, state_manager: StateManager,
                 notifier: Notifier, config: dict):
        self.controlm = controlm
        self.sm = state_manager
        self.notifier = notifier
        self.cadena_jobs = config["cadena_jobs"]
        self._inicio_tiempo = None

    def ejecutar(self, fechas_faltantes: List[int]) -> bool:
        """
        Ejecuta el recovery corto: relanza el job directamente.
        No modifica parámetros de Teradata, por lo que no requiere rollback.
        """
        self._inicio_tiempo = time.time()
        self.sm.inicializar(fechas_faltantes, "SHORT")
        self.notifier.notificar_inicio(self.sm.execution_id, fechas_faltantes, "SHORT")

        try:
            logger.info("--- SHORT RECOVERY: Relanzando HDP_GVP_D_QG ---")
            run_id = self.controlm.lanzar_job()
            if not run_id:
                raise RuntimeError("No se pudo obtener run_id del job en ControlM")

            self.sm.avanzar("JOB_LANZADO", f"run_id: {run_id}")

            exito = self.controlm.monitorear_job(run_id)
            if not exito:
                raise RuntimeError(f"El job HDP_GVP_D_QG falló. run_id: {run_id}")

            self.sm.avanzar("WRK_VALIDADA", "Short recovery: job ejecutado")

            # Ejecutar la cadena de jobs
            logger.info("--- SHORT RECOVERY: Ejecutando cadena de jobs ---")
            for nombre_job in self.cadena_jobs:
                exito_job = self.controlm.lanzar_job_cadena(nombre_job)
                if not exito_job:
                    raise RuntimeError(f"Job de cadena '{nombre_job}' falló")

            self.sm.avanzar("CADENA_EJECUTADA")
            self.sm.avanzar("FINALIZADO")
            self.sm.limpiar_json()

            duracion = int(time.time() - self._inicio_tiempo)
            self.notifier.notificar_finalizacion(
                self.sm.execution_id, "SHORT", fechas_faltantes, duracion
            )
            return True

        except Exception as e:
            logger.error(f"Error en ShortRecovery: {e}")
            # Short recovery no modifica parámetros, el rollback no es necesario
            self.sm.avanzar("ERROR_CON_ROLLBACK_OK", str(e)[:500])
            self.notifier.notificar_error(
                self.sm.execution_id, self.sm.estado_actual,
                str(e), True, fechas_faltantes
            )
            return False
