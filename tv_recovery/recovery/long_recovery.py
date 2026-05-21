"""
long_recovery.py
Orquestador del recovery largo (> 2 días).
Implementa la WA completa del documento con manejo de estado garantizado.
Si cualquier paso falla, ejecuta el rollback automáticamente.
"""

import logging
import time
from typing import List, Optional

from modules.detector import calcular_fecha_inicio_fe
from modules.state_manager import StateManager
from modules.teradata_ops import TeradataOps
from modules.controlm_client import ControlMClient
from modules.notifier import Notifier

logger = logging.getLogger(__name__)


class LongRecovery:
    def __init__(self, td_ops: TeradataOps, controlm: ControlMClient,
                 state_manager: StateManager, notifier: Notifier,
                 config: dict):
        self.td_ops = td_ops
        self.controlm = controlm
        self.sm = state_manager
        self.notifier = notifier
        self.config = config
        self.cadena_jobs = config["cadena_jobs"]

        # Valores que se guardan antes de modificar para garantizar el rollback
        self._fecha_inicio_fe_original: Optional[int] = None
        self._filtro_origen_original: Optional[str] = None
        self._inicio_tiempo = None

    def ejecutar(self, fechas_faltantes: List[int]) -> bool:
        """
        Ejecuta el flujo completo de recovery largo.

        Args:
            fechas_faltantes: Lista de fechas a reprocesar en formato YYYYMMDD

        Returns:
            True si el proceso finalizó exitosamente, False si hubo errores.
        """
        self._inicio_tiempo = time.time()
        self.sm.inicializar(fechas_faltantes, "LONG")
        self.notifier.notificar_inicio(
            self.sm.execution_id, fechas_faltantes, "LONG"
        )

        try:
            self._paso_backup(fechas_faltantes)
            self._paso_modificar_parametros(fechas_faltantes)
            self._paso_vaciar_wrk()
            self._paso_actualizar_checkpoint(fechas_faltantes)
            self._paso_lanzar_job(fechas_faltantes)
            self._paso_ejecutar_cadena()
            self._paso_rollback()
            self._paso_finalizar(fechas_faltantes)
            return True

        except Exception as e:
            return self._manejar_error(e, fechas_faltantes)

    # ================================================================
    # PASOS DEL PROCESO
    # ================================================================

    def _paso_backup(self, fechas_faltantes: List[int]):
        """Paso 0: Crear backups antes de modificar nada."""
        logger.info("--- PASO 0: Creando backups de seguridad ---")
        self.td_ops.crear_backup_parametros(self.sm.execution_id)
        self.td_ops.crear_backup_log_ejecucion(self.sm.execution_id)

        # Guardar el valor REAL de FECHA_inicio_FE ANTES de modificarlo
        self._fecha_inicio_fe_original = self.td_ops.obtener_fecha_inicio_fe_actual()

        # Guardar el valor REAL de FILTRO_ORIGEN ANTES de modificarlo
        self._filtro_origen_original = self.td_ops.obtener_filtro_origen_actual()

        # Persistir ambos valores en el JSON de estado para poder usarlos
        # en un rollback de una ejecucion posterior (si esta falla y queda incompleta)
        self.sm.guardar_dato_extra("fecha_inicio_fe_original", self._fecha_inicio_fe_original)
        self.sm.guardar_dato_extra("filtro_origen_original", self._filtro_origen_original)

        self.sm.avanzar(
            "BACKUP_OK",
            f"FECHA_inicio_FE original: {self._fecha_inicio_fe_original} | "
            f"FILTRO_ORIGEN original: {self._filtro_origen_original[:80]}"
        )

    def _paso_modificar_parametros(self, fechas_faltantes: List[int]):
        """Paso 1: Modificar FILTRO_ORIGEN y holdear procesos auxiliares."""
        logger.info("--- PASO 1: Modificando parametros de transferencia ---")

        # Construir el filtro con las fechas específicas
        filtro = self._construir_filtro(fechas_faltantes)
        self.td_ops.actualizar_filtro_origen(filtro)
        self.td_ops.holdear_procesos()

        # Validar que los cambios se aplicaron correctamente
        if not self.td_ops.validar_parametros_modificados():
            raise ValueError("Los parametros no se modificaron correctamente en Teradata")

        self.sm.avanzar("PARAMETROS_MODIFICADOS", f"Filtro: {filtro}")

    def _paso_vaciar_wrk(self):
        """Paso 2: Vaciar la tabla WRK."""
        logger.info("--- PASO 2: Vaciando tabla WRK ---")
        self.td_ops.vaciar_wrk()
        self.sm.avanzar("WRK_VACIADA")

    def _paso_actualizar_checkpoint(self, fechas_faltantes: List[int]):
        """Paso 3: Actualizar FECHA_inicio_FE para que el job procese las fechas faltantes."""
        logger.info("--- PASO 3: Actualizando checkpoint de fecha ---")
        nueva_fecha_fe = self._calcular_fecha_inicio_fe(fechas_faltantes)
        self.td_ops.actualizar_fecha_inicio_fe(nueva_fecha_fe)
        self.sm.avanzar("CHECKPOINT_ACTUALIZADO", f"FECHA_inicio_FE nueva: {nueva_fecha_fe}")

    def _paso_lanzar_job(self, fechas_faltantes: List[int]):
        """Paso 4: Lanzar HDP_GVP_D_QG en ControlM y verificar resultado."""
        logger.info("--- PASO 4: Lanzando HDP_GVP_D_QG en ControlM ---")

        run_id = self.controlm.lanzar_job()
        if not run_id:
            raise RuntimeError("No se pudo obtener run_id del job en ControlM")

        self.sm.avanzar("JOB_LANZADO", f"run_id: {run_id}")

        # Monitorear hasta que termine (con reintentos ante error 9134)
        exito = self.controlm.monitorear_job(run_id)
        if not exito:
            raise RuntimeError(
                f"El job HDP_GVP_D_QG fallo definitivamente después de los reintentos. run_id: {run_id}"
            )

        # En mock mode el job no popula WRK realmente — insertar filas dummy para simular
        if self.config.get("controlm", {}).get("mock_mode", False):
            logger.info("[MOCK] Poblando WRK con datos de simulacion...")
            self.td_ops.poblar_wrk_mock(fechas_faltantes)

        # Validar que la WRK tenga los datos esperados
        if not self.td_ops.validar_wrk(fechas_faltantes):
            raise ValueError(
                f"La tabla WRK no contiene todas las fechas esperadas después del job: {fechas_faltantes}"
            )

        self.sm.avanzar("WRK_VALIDADA", "WRK validada con todas las fechas esperadas")

    def _paso_ejecutar_cadena(self):
        """Paso 5: Ejecutar los jobs de la cadena en orden."""
        logger.info("--- PASO 5: Ejecutando cadena de jobs ---")

        for nombre_job in self.cadena_jobs:
            logger.info(f"Ejecutando job: {nombre_job}")
            exito = self.controlm.lanzar_job_cadena(nombre_job)
            if not exito:
                raise RuntimeError(f"El job de cadena '{nombre_job}' fallo")
            logger.info(f"Job {nombre_job}: OK")

        self.sm.avanzar("CADENA_EJECUTADA", f"Jobs ejecutados: {self.cadena_jobs}")

    def _paso_rollback(self):
        """Paso 6: Restaurar todos los parámetros originales en Teradata."""
        logger.info("--- PASO 6: Ejecutando rollback de parametros ---")

        fecha_fe_rollback = self._fecha_inicio_fe_original
        exito = self.td_ops.ejecutar_rollback_completo(
            fecha_fe_rollback,
            filtro_origen_original=self._filtro_origen_original
        )
        if not exito:
            raise RuntimeError("El rollback de parametros tuvo errores. Revisar logs.")

        self.sm.avanzar("ROLLBACK_OK")

    def _paso_finalizar(self, fechas_faltantes: List[int]):
        """Paso 7: Registrar finalización exitosa y notificar."""
        duracion = int(time.time() - self._inicio_tiempo)
        self.sm.avanzar("FINALIZADO", f"Duracion: {duracion}s")
        self.sm.limpiar_json()

        self.notifier.notificar_finalizacion(
            self.sm.execution_id,
            "LONG",
            fechas_faltantes,
            duracion
        )
        logger.info(f"Recovery LONG finalizado exitosamente en {duracion}s")

    # ================================================================
    # MANEJO DE ERRORES Y ROLLBACK DE EMERGENCIA
    # ================================================================

    def _manejar_error(self, error: Exception, fechas_faltantes: List[int]) -> bool:
        """
        Ante cualquier falla: intenta el rollback y notifica según el resultado.
        """
        estado_al_fallar = self.sm.estado_actual
        logger.error(f"Error en LongRecovery (estado: {estado_al_fallar}): {error}")

        rollback_exitoso = False

        # Solo ejecutar rollback si ya modificamos algo en Teradata
        if self.sm.requiere_rollback() and self._fecha_inicio_fe_original is not None:
            logger.warning("Ejecutando rollback de emergencia...")
            try:
                rollback_exitoso = self.td_ops.ejecutar_rollback_completo(
                    self._fecha_inicio_fe_original,
                    filtro_origen_original=self._filtro_origen_original
                )
                estado_final = "ERROR_CON_ROLLBACK_OK" if rollback_exitoso else "ERROR_SIN_ROLLBACK"
                self.sm.avanzar(estado_final, str(error)[:500])
            except Exception as rollback_error:
                logger.error(f"Error critico durante el rollback: {rollback_error}")
                self.sm.avanzar(
                    "ERROR_SIN_ROLLBACK",
                    f"Error original: {error}. Error rollback: {rollback_error}"
                )
        else:
            # Error antes de modificar parámetros, no necesita rollback
            rollback_exitoso = True
            self.sm.avanzar("ERROR_CON_ROLLBACK_OK", f"Error antes de modificar parametros: {error}")

        self.notifier.notificar_error(
            self.sm.execution_id,
            estado_al_fallar,
            str(error),
            rollback_exitoso,
            fechas_faltantes
        )

        return False

    # ================================================================
    # HELPERS
    # ================================================================

    def _construir_filtro(self, fechas: List[int]) -> str:
        """Construye el FILTRO_ORIGEN con las fechas específicas."""
        fechas_str = ", ".join(str(f) for f in fechas)
        return f"And Fecha in ({fechas_str})"

    def _calcular_fecha_inicio_fe(self, fechas: List[int]) -> int:
        """
        Delega a la funcion canonica en detector.py para evitar duplicacion.
        Calcula FECHA_inicio_FE: dia anterior a la fecha minima en formato 1YYMMDD.
        """
        return calcular_fecha_inicio_fe(fechas)
