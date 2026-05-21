"""
sftp_handler.py
Búsqueda y descarga de archivos desde el SFTP cuando no están en Hadoop.
"""

import logging
import os
import re
import time
from typing import List, Dict
from datetime import datetime

logger = logging.getLogger(__name__)

_SFTP_MAX_REINTENTOS = 3
_SFTP_BACKOFF_SEGUNDOS = 5   # espera: 5s, 10s, 15s entre intentos


class SFTPHandler:
    def __init__(self, config: dict):
        self.host = config["sftp"]["host"]
        self.port = config["sftp"].get("port", 22)
        self.user = config["sftp"]["user"]
        self.password = config["sftp"]["password"]
        self.base_path = config["sftp"]["base_path"]
        self.local_path = config["sftp"]["local_download_path"]
        os.makedirs(self.local_path, exist_ok=True)

    def _conectar(self):
        """
        Crea y retorna una conexion SFTP usando paramiko.
        Reintenta hasta _SFTP_MAX_REINTENTOS veces con backoff lineal
        para tolerar desconexiones transitorias.
        """
        try:
            import paramiko
        except ImportError:
            raise ImportError("Libreria 'paramiko' no instalada. Ejecutar: pip install paramiko")

        ultimo_error = None
        for intento in range(1, _SFTP_MAX_REINTENTOS + 1):
            try:
                ssh = paramiko.SSHClient()
                ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
                ssh.connect(self.host, port=self.port, username=self.user, password=self.password)
                sftp = ssh.open_sftp()
                if intento > 1:
                    logger.info(f"Conexion SFTP exitosa en intento {intento}/{_SFTP_MAX_REINTENTOS}")
                return ssh, sftp
            except Exception as e:
                ultimo_error = e
                if intento < _SFTP_MAX_REINTENTOS:
                    espera = _SFTP_BACKOFF_SEGUNDOS * intento
                    logger.warning(
                        f"Intento {intento}/{_SFTP_MAX_REINTENTOS} de conexion SFTP fallido: {e}. "
                        f"Reintentando en {espera}s..."
                    )
                    time.sleep(espera)

        raise ConnectionError(
            f"No se pudo conectar al SFTP {self.host} despues de {_SFTP_MAX_REINTENTOS} intentos. "
            f"Ultimo error: {ultimo_error}"
        )

    def listar_archivos_disponibles(self) -> List[str]:
        """Lista todos los archivos disponibles en el directorio base del SFTP."""
        ssh, sftp = self._conectar()
        try:
            archivos = sftp.listdir(self.base_path)
            logger.info(f"SFTP: {len(archivos)} archivos encontrados en {self.base_path}")
            return archivos
        except Exception as e:
            logger.error(f"Error al listar archivos en SFTP: {e}")
            raise
        finally:
            sftp.close()
            ssh.close()

    def buscar_archivos_por_fechas(self, fechas: List[int]) -> Dict[int, List[str]]:
        """
        Busca en el SFTP los archivos correspondientes a cada fecha faltante.

        Args:
            fechas: Lista de fechas en formato YYYYMMDD

        Returns:
            Dict con fecha -> lista de archivos encontrados para esa fecha
        """
        archivos_disponibles = self.listar_archivos_disponibles()
        resultado = {}

        for fecha in fechas:
            # El nombre del archivo usa formato YYYY-MM-DD (con guiones).
            # Ej: OBArgentinaIPTV_CALICUX_Report_Session_Local_Timezone_2026-03-30_000000.csv.bz2
            # Convertimos YYYYMMDD -> YYYY-MM-DD para que el match funcione.
            fecha_str = str(fecha)
            fecha_con_guiones = f"{fecha_str[:4]}-{fecha_str[4:6]}-{fecha_str[6:]}"
            archivos_fecha = [
                a for a in archivos_disponibles
                if fecha_con_guiones in a
            ]
            resultado[fecha] = archivos_fecha
            if archivos_fecha:
                logger.info(f"SFTP: {len(archivos_fecha)} archivos encontrados para fecha {fecha}")
            else:
                logger.warning(f"SFTP: No se encontraron archivos para fecha {fecha}")

        return resultado

    def descargar_archivos(self, archivos_por_fecha: Dict[int, List[str]]) -> Dict[int, List[str]]:
        """
        Descarga los archivos encontrados al directorio local.

        Returns:
            Dict con fecha -> lista de rutas locales de archivos descargados
        """
        ssh, sftp = self._conectar()
        archivos_locales = {}

        try:
            for fecha, archivos in archivos_por_fecha.items():
                archivos_locales[fecha] = []
                for archivo in archivos:
                    ruta_remota = os.path.join(self.base_path, archivo)
                    ruta_local = os.path.join(self.local_path, archivo)
                    try:
                        sftp.get(ruta_remota, ruta_local)
                        archivos_locales[fecha].append(ruta_local)
                        logger.info(f"Descargado: {ruta_remota} -> {ruta_local}")
                    except Exception as e:
                        logger.error(f"Error al descargar {ruta_remota}: {e}")
        finally:
            sftp.close()
            ssh.close()

        return archivos_locales

    def obtener_archivos_faltantes(self, fechas: List[int]) -> List[int]:
        """
        Retorna la lista de fechas para las cuales NO se encontraron archivos en SFTP.
        """
        archivos_por_fecha = self.buscar_archivos_por_fechas(fechas)
        return [fecha for fecha, archivos in archivos_por_fecha.items() if not archivos]
