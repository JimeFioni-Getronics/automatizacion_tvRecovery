"""
controlm_client.py
Cliente para interactuar con la API REST de ControlM.
Incluye modo mock para desarrollo/testing mientras no se tenga la documentación de la API.

Cuando se obtenga la documentación de ControlM, reemplazar los métodos
_llamar_api_* con la implementación real sin modificar el resto del código.
"""

import logging
import time
import requests
from typing import Optional

logger = logging.getLogger(__name__)

# Estados posibles de un job en ControlM
ESTADO_EJECUTANDO = "Executing"
ESTADO_EXITOSO = "Ended OK"
ESTADO_FALLIDO = "Ended Not OK"
ESTADO_HOLD = "Wait Host"


class ControlMClient:
    def __init__(self, config: dict):
        self.api_url = config["controlm"]["api_url"]
        self.user = config["controlm"]["user"]
        self.password = config["controlm"]["password"]
        self.job_name = config["controlm"]["job_name"]
        self.server = config["controlm"]["server"]
        self.mock_mode = config["controlm"].get("mock_mode", True)
        self.max_reintentos = config["recovery"]["max_reintentos_job"]
        self.intervalo_polling = config["recovery"]["intervalo_polling_job"]
        self.timeout = config["recovery"]["timeout_job"]
        self._token = None

        if self.mock_mode:
            logger.warning("ControlM client en modo MOCK. Las llamadas seran simuladas.")
        else:
            logger.info(f"ControlM client en modo REAL. API URL: {self.api_url} | Job: {self.job_name}")

    # ================================================================
    # MÉTODOS PÚBLICOS (interfaz estable, no cambiar cuando se integre la API real)
    # ================================================================

    def lanzar_job(self) -> Optional[str]:
        """
        Lanza el job HDP_GVP_D_QG en ControlM.
        Retorna el run_id del job lanzado, o None si falló.
        """
        if self.mock_mode:
            return self._mock_lanzar_job()
        return self._lanzar_job_real()

    def monitorear_job(self, run_id: str) -> bool:
        """
        Monitorea el job hasta que termine o se alcance el timeout.
        Maneja reintentos automáticos ante error code 9134 (timeout DataStage).

        Returns:
            True si el job terminó exitosamente, False si falló definitivamente.
        """
        if self.mock_mode:
            return self._mock_monitorear_job(run_id)
        return self._monitorear_job_real(run_id)

    def lanzar_job_cadena(self, nombre_job: str) -> bool:
        """
        Lanza un job individual de la cadena DW-HUB_EDW_CONSUMOS_TELEVISION.
        Espera a que termine antes de retornar.
        """
        if self.mock_mode:
            return self._mock_lanzar_job_cadena(nombre_job)
        return self._lanzar_job_cadena_real(nombre_job)

    # ================================================================
    # IMPLEMENTACIÓN MOCK (para desarrollo sin API de ControlM)
    # ================================================================

    def _mock_lanzar_job(self) -> str:
        logger.info(f"[MOCK] Lanzando job {self.job_name} en ControlM")
        time.sleep(2)  # Simular latencia de red
        run_id = f"MOCK_RUN_{int(time.time())}"
        logger.info(f"[MOCK] Job lanzado con run_id: {run_id}")
        return run_id

    def _mock_monitorear_job(self, run_id: str) -> bool:
        logger.info(f"[MOCK] Monitoreando job {run_id}...")
        time.sleep(3)  # Simular tiempo de ejecución
        logger.info(f"[MOCK] Job {run_id} finalizado exitosamente (simulado)")
        return True

    def _mock_lanzar_job_cadena(self, nombre_job: str) -> bool:
        logger.info(f"[MOCK] Ejecutando job de cadena: {nombre_job}")
        time.sleep(1)
        logger.info(f"[MOCK] Job {nombre_job} finalizado exitosamente (simulado)")
        return True

    # ================================================================
    # IMPLEMENTACIÓN REAL (completar cuando se tenga la API de ControlM)
    # TODO: Reemplazar con implementación real basada en documentación de ControlM
    # ================================================================

    def _autenticar(self):
        """Obtiene token de autenticación de la API de ControlM."""
        # TODO: Implementar con documentación real de ControlM
        # Endpoint típico: POST /automation-api/session/login
        endpoint = f"{self.api_url}/session/login"
        payload = {"username": self.user, "password": self.password}
        response = requests.post(endpoint, json=payload, verify=False)
        response.raise_for_status()
        self._token = response.json().get("token")
        logger.info("Autenticación ControlM OK")

    def _headers(self) -> dict:
        if not self._token:
            self._autenticar()
        return {"Authorization": f"Bearer {self._token}"}

    def _lanzar_job_real(self) -> Optional[str]:
        """
        TODO: Implementar con documentación real de ControlM.
        Endpoint típico: POST /automation-api/run
        """
        raise NotImplementedError(
            "Integración real con ControlM pendiente. "
            "Configurar mock_mode: false en config.yaml solo cuando esté implementado."
        )

    def _monitorear_job_real(self, run_id: str) -> bool:
        """
        TODO: Implementar con documentación real de ControlM.
        Endpoint típico: GET /automation-api/run/status/{run_id}
        Manejar error code 9134 (timeout DataStage) con reintentos.
        """
        raise NotImplementedError("Integración real con ControlM pendiente.")

    def _lanzar_job_cadena_real(self, nombre_job: str) -> bool:
        """
        TODO: Implementar con documentación real de ControlM.
        """
        raise NotImplementedError("Integración real con ControlM pendiente.")
