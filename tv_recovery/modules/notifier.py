"""
notifier.py
Envio de notificaciones por mail para todos los escenarios del recovery.
"""

import smtplib
import logging
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime
from typing import List

logger = logging.getLogger(__name__)


class Notifier:
    def __init__(self, config: dict):
        self.smtp_host = config["notificaciones"]["smtp_host"]
        self.smtp_port = config["notificaciones"]["smtp_port"]
        self.smtp_user = config["notificaciones"]["smtp_user"]
        self.smtp_password = config["notificaciones"]["smtp_password"]
        self.destinatarios = config["notificaciones"]["destinatarios"]
        self.remitente = config["notificaciones"]["remitente"]
        # Datos SFTP para incluir en notificaciones (sin hard-codear)
        self.sftp_host = config.get("sftp", {}).get("host", "")
        self.sftp_user = config.get("sftp", {}).get("user", "")
        self.sftp_base_path = config.get("sftp", {}).get("base_path", "")

    def _enviar(self, asunto: str, cuerpo_html: str):
        """Metodo base para envio de mail."""
        try:
            msg = MIMEMultipart("alternative")
            msg["Subject"] = asunto
            msg["From"] = self.remitente
            msg["To"] = ", ".join(self.destinatarios)
            msg.attach(MIMEText(cuerpo_html, "html"))

            with smtplib.SMTP(self.smtp_host, self.smtp_port) as server:
                if self.smtp_user:
                    server.login(self.smtp_user, self.smtp_password)
                server.sendmail(self.remitente, self.destinatarios, msg.as_string())

            logger.info(f"Mail enviado: {asunto}")
        except Exception as e:
            logger.error(f"Error al enviar mail '{asunto}': {e}")

    def notificar_inicio(self, execution_id: str, fechas_faltantes: list, tipo_recovery: str):
        """Notifica el inicio de un proceso de recovery."""
        fechas_str = ", ".join(str(f) for f in fechas_faltantes)
        asunto = f"[TV Recovery] Inicio de recovery - {datetime.now().strftime('%d/%m/%Y %H:%M')}"
        cuerpo = f"""
        <html><body style="font-family: Arial, sans-serif;">
        <h2 style="color: #2196F3;">Recovery F_TR_Consumos_TV_D - Iniciado</h2>
        <table border="1" cellpadding="8" style="border-collapse: collapse;">
            <tr><td><b>Execution ID</b></td><td>{execution_id}</td></tr>
            <tr><td><b>Tipo de Recovery</b></td><td>{tipo_recovery}</td></tr>
            <tr><td><b>Fechas faltantes detectadas</b></td><td>{fechas_str}</td></tr>
            <tr><td><b>Hora de inicio</b></td><td>{datetime.now().strftime('%d/%m/%Y %H:%M:%S')}</td></tr>
        </table>
        <p>El proceso de recovery se esta ejecutando automaticamente.
        Recibiras una notificacion al finalizar.</p>
        </body></html>
        """
        self._enviar(asunto, cuerpo)

    def notificar_archivos_no_encontrados(self, execution_id: str, fechas_faltantes: list,
                                           archivos_faltantes: list):
        """
        Notifica que los archivos no estan en SFTP y se debe iniciar un ticket.
        Este es el escenario donde el proceso NO puede continuar automaticamente.
        """
        fechas_str = ", ".join(str(f) for f in fechas_faltantes)
        archivos_str = "<br>".join(archivos_faltantes)
        ruta_sftp = f"sftp {self.sftp_user}@{self.sftp_host} {self.sftp_base_path}"
        asunto = f"[TV Recovery] ACCION REQUERIDA - Archivos faltantes en SFTP - {datetime.now().strftime('%d/%m/%Y')}"
        cuerpo = f"""
        <html><body style="font-family: Arial, sans-serif;">
        <h2 style="color: #FF9800;">Archivos no encontrados - Iniciar ticket al area tecnica</h2>
        <p style="background-color: #FFF3E0; padding: 10px; border-left: 4px solid #FF9800;">
            El proceso de recovery automatico <b>no puede continuar</b>.
            Los archivos de las fechas faltantes no fueron encontrados en el SFTP.
            Se requiere iniciar un ticket al area tecnica para solicitarlos.
        </p>
        <table border="1" cellpadding="8" style="border-collapse: collapse;">
            <tr><td><b>Execution ID</b></td><td>{execution_id}</td></tr>
            <tr><td><b>Fechas faltantes en Teradata</b></td><td>{fechas_str}</td></tr>
            <tr><td><b>Archivos no encontrados en SFTP</b></td><td>{archivos_str}</td></tr>
            <tr><td><b>Ruta SFTP consultada</b></td><td>{ruta_sftp}</td></tr>
            <tr><td><b>Hora de deteccion</b></td><td>{datetime.now().strftime('%d/%m/%Y %H:%M:%S')}</td></tr>
        </table>
        <h3>Accion requerida:</h3>
        <ol>
            <li>Iniciar ticket al area tecnica solicitando los archivos faltantes</li>
            <li>Una vez disponibles los archivos en SFTP, el proceso puede reejecutarse manualmente
                o esperar la proxima ejecucion automatica</li>
        </ol>
        </body></html>
        """
        self._enviar(asunto, cuerpo)

    def notificar_error(self, execution_id: str, estado_al_fallar: str,
                        error: str, rollback_exitoso: bool, fechas_faltantes: list):
        """Notifica una falla en cualquier paso del recovery."""
        color = "#4CAF50" if rollback_exitoso else "#F44336"
        estado_rollback = (
            "Rollback ejecutado exitosamente"
            if rollback_exitoso
            else "ROLLBACK FALLIDO - Requiere intervencion manual"
        )
        fechas_str = ", ".join(str(f) for f in fechas_faltantes)
        nivel = "ERROR CRITICO" if not rollback_exitoso else "ERROR"
        asunto = f"[TV Recovery] {nivel} en recovery - {datetime.now().strftime('%d/%m/%Y %H:%M')}"
        acciones_manuales = ""
        if not rollback_exitoso:
            acciones_manuales = f"""
            <h3>Acciones manuales requeridas:</h3>
            <ol>
                <li>Verificar el estado de PARAMETROS_TRANSFERENCIA_GENERICA para Transferencia_ID = 99</li>
                <li>Verificar AGRUPADOR_CD de los procesos 50,51,100,101,102,103,104</li>
                <li>Verificar FECHA_inicio_FE en LOG_PROCESO_ULTIMA_EJECUCION para PROCESO_ID = 291486</li>
                <li>Revisar el log en AR_PROD_SANDBOX.TV_RECOVERY_LOG para execution_id = {execution_id}</li>
            </ol>
            """
        alerta_critica = ""
        if not rollback_exitoso:
            alerta_critica = """
            <p style='background-color:#FFEBEE; padding:10px; border-left:4px solid #F44336;'>
            <b>ATENCION: El rollback fallo. Los parametros de Teradata pueden estar en estado
            inconsistente. Se requiere intervencion manual inmediata.</b></p>
            """
        cuerpo = f"""
        <html><body style="font-family: Arial, sans-serif;">
        <h2 style="color: #F44336;">Error en Recovery F_TR_Consumos_TV_D</h2>
        {alerta_critica}
        <table border="1" cellpadding="8" style="border-collapse: collapse;">
            <tr><td><b>Execution ID</b></td><td>{execution_id}</td></tr>
            <tr><td><b>Estado al momento del error</b></td><td>{estado_al_fallar}</td></tr>
            <tr><td><b>Fechas afectadas</b></td><td>{fechas_str}</td></tr>
            <tr><td><b>Error</b></td><td><code>{error[:500]}</code></td></tr>
            <tr><td><b>Estado del rollback</b></td>
                <td style="color:{color}"><b>{estado_rollback}</b></td></tr>
            <tr><td><b>Hora del error</b></td><td>{datetime.now().strftime('%d/%m/%Y %H:%M:%S')}</td></tr>
        </table>
        {acciones_manuales}
        </body></html>
        """
        self._enviar(asunto, cuerpo)

    def notificar_finalizacion(self, execution_id: str, tipo_recovery: str,
                               fechas_procesadas: list, duracion_segundos: int):
        """Notifica la finalizacion exitosa del recovery con resumen completo."""
        fechas_str = ", ".join(str(f) for f in fechas_procesadas)
        minutos = duracion_segundos // 60
        segundos = duracion_segundos % 60
        asunto = f"[TV Recovery] Recovery finalizado exitosamente - {datetime.now().strftime('%d/%m/%Y %H:%M')}"
        cuerpo = f"""
        <html><body style="font-family: Arial, sans-serif;">
        <h2 style="color: #4CAF50;">Recovery F_TR_Consumos_TV_D - Finalizado exitosamente</h2>
        <table border="1" cellpadding="8" style="border-collapse: collapse;">
            <tr><td><b>Execution ID</b></td><td>{execution_id}</td></tr>
            <tr><td><b>Tipo de Recovery</b></td><td>{tipo_recovery}</td></tr>
            <tr><td><b>Fechas procesadas</b></td><td>{fechas_str}</td></tr>
            <tr><td><b>Cantidad de fechas</b></td><td>{len(fechas_procesadas)}</td></tr>
            <tr><td><b>Duracion total</b></td><td>{minutos}m {segundos}s</td></tr>
            <tr><td><b>Hora de finalizacion</b></td><td>{datetime.now().strftime('%d/%m/%Y %H:%M:%S')}</td></tr>
        </table>
        <p style="background-color: #E8F5E9; padding: 10px; border-left: 4px solid #4CAF50;">
            Los parametros de Teradata fueron restaurados correctamente.
            La cadena diaria operara con normalidad en la proxima ejecucion.
        </p>
        </body></html>
        """
        self._enviar(asunto, cuerpo)
