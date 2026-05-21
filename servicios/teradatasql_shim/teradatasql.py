"""
teradatasql.py — Shim de compatibilidad: redirige teradatasql → PostgreSQL
===========================================================================
Copiar este archivo a tv_recovery/ (mismo nivel que main.py).
Python lo encontrará antes del paquete teradatasql real instalado via pip.

Permite ejecutar todo el proyecto tv_recovery contra el contenedor PostgreSQL
de simulación sin modificar ningún módulo del proyecto.

REQUISITO: pip install psycopg2-binary

CONFIGURACIÓN (variables de entorno, todos tienen defaults):
  TD_SIM_HOST   Host del PostgreSQL de simulación  (default: localhost)
  TD_SIM_PORT   Puerto                              (default: 5432)
  TD_SIM_DB     Base de datos                       (default: teradata_sim)
  TD_SIM_USER   Usuario                             (default: tvrecovery)
  TD_SIM_PASS   Contraseña                          (default: tv_recovery_pass_2024)

TRANSFORMACIONES SQL que aplica automáticamente:
  1. CREATE MULTISET TABLE → CREATE TABLE
  2. WITH DATA / NO FALLBACK / PRIMARY INDEX / journal options → eliminados
  3. SELECT TOP N → SELECT ... LIMIT N
  4. CURRENT_DATE - N → to_char((CURRENT_DATE - N days), 'YYYYMMDD')::INT
  5. DBC.TablesV → information_schema.tables  (con mapeo de columnas)
"""

import os
import re
import logging

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuración de conexión al PostgreSQL de simulación
# ---------------------------------------------------------------------------
_SIM = {
    "host":     os.environ.get("TD_SIM_HOST", "localhost"),
    "port":     int(os.environ.get("TD_SIM_PORT", "5432")),
    "dbname":   os.environ.get("TD_SIM_DB",   "teradata_sim"),
    "user":     os.environ.get("TD_SIM_USER", "tvrecovery"),
    "password": os.environ.get("TD_SIM_PASS", "tv_recovery_pass_2024"),
}


# ---------------------------------------------------------------------------
# Punto de entrada público: connect()
# ---------------------------------------------------------------------------

def connect(host=None, user=None, password=None, database=None, **kwargs):
    """
    Reemplaza teradatasql.connect().
    Ignora los parámetros de Teradata y conecta al PostgreSQL de simulación.
    """
    try:
        import psycopg2
    except ImportError:
        raise ImportError(
            "[teradatasql SHIM] psycopg2 no instalado. "
            "Ejecutar: pip install psycopg2-binary"
        )

    logger.info(
        f"[teradatasql SHIM] Conectando a PostgreSQL de simulación "
        f"{_SIM['host']}:{_SIM['port']}/{_SIM['dbname']}"
    )
    pg_conn = psycopg2.connect(**_SIM)
    pg_conn.autocommit = False
    return _Connection(pg_conn)


# ---------------------------------------------------------------------------
# Wrapper de conexión (interfaz compatible con teradatasql)
# ---------------------------------------------------------------------------

class _Connection:
    def __init__(self, pg_conn):
        self._conn = pg_conn

    def cursor(self):
        return _Cursor(self._conn.cursor())

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


# ---------------------------------------------------------------------------
# Wrapper de cursor (interfaz compatible con teradatasql)
# ---------------------------------------------------------------------------

class _Cursor:
    def __init__(self, pg_cursor):
        self._cur = pg_cursor

    def execute(self, query, params=None):
        translated = _sanitize(query)
        try:
            self._cur.execute(translated, params)
        except Exception as e:
            logger.debug("[SHIM] SQL original:\n%s", query.strip())
            logger.debug("[SHIM] SQL traducido:\n%s", translated.strip())
            logger.error("[SHIM] Error PostgreSQL: %s", e)
            raise

    def fetchall(self):
        return self._cur.fetchall()

    def fetchone(self):
        return self._cur.fetchone()

    @property
    def rowcount(self):
        return self._cur.rowcount

    @property
    def description(self):
        return self._cur.description

    def close(self):
        self._cur.close()

    def __iter__(self):
        return iter(self._cur)


# ---------------------------------------------------------------------------
# Motor de traducción SQL: Teradata → PostgreSQL
# ---------------------------------------------------------------------------

def _sanitize(sql: str) -> str:
    """
    Transforma las construcciones SQL específicas de Teradata
    a su equivalente en PostgreSQL.
    """
    s = sql

    # ---- 1. SELECT TOP N → SELECT ... LIMIT N ----
    # Detectar SELECT TOP N al inicio de cualquier subquery o statement
    top_match = re.search(r'\b(SELECT)\s+TOP\s+(\d+)\b', s, re.IGNORECASE)
    if top_match:
        n = top_match.group(2)
        # Reemplazar SELECT TOP N por SELECT
        s = s[:top_match.start()] + 'SELECT' + s[top_match.end():]
        # Agregar LIMIT N al final (antes del punto y coma si lo hay)
        s = s.rstrip()
        if s.endswith(';'):
            s = s[:-1].rstrip() + f'\nLIMIT {n}'
        else:
            s += f'\nLIMIT {n}'

    # ---- 2. CREATE MULTISET TABLE / SET TABLE → CREATE TABLE ----
    s = re.sub(r'\bCREATE\s+(MULTISET|SET)\s+TABLE\b', 'CREATE TABLE',
               s, flags=re.IGNORECASE)

    # ---- 3. Opciones DDL Teradata → eliminar ----
    # (aparecen entre el nombre de la tabla y el paréntesis de columnas,
    #  o al final en CREATE TABLE AS)
    s = re.sub(r',?\s*NO\s+FALLBACK\b',           '', s, flags=re.IGNORECASE)
    s = re.sub(r',?\s*NO\s+BEFORE\s+JOURNAL\b',   '', s, flags=re.IGNORECASE)
    s = re.sub(r',?\s*NO\s+AFTER\s+JOURNAL\b',    '', s, flags=re.IGNORECASE)
    s = re.sub(r',?\s*CHECKSUM\s*=\s*\w+',        '', s, flags=re.IGNORECASE)
    s = re.sub(r',?\s*DEFAULT\s+MERGEBLOCKRATIO\b','', s, flags=re.IGNORECASE)

    # ---- 4. WITH DATA (en CREATE TABLE AS SELECT) → eliminar ----
    # PostgreSQL acepta CREATE TABLE t AS (SELECT ...) sin WITH DATA
    s = re.sub(r'\bWITH\s+DATA\b', '', s, flags=re.IGNORECASE)

    # ---- 5. PRIMARY INDEX (...) → eliminar ----
    s = re.sub(r',?\s*PRIMARY\s+INDEX\s*\([^)]*\)', '', s, flags=re.IGNORECASE)

    # ---- 6. CURRENT_DATE arithmetic → YYYYMMDD integer ----
    # Solo aplica FUERA de literales de string (entre comillas simples).
    # Evita transformar CURRENT_DATE dentro de valores como FILTRO_ORIGEN.
    s = _transform_current_date_outside_strings(s)

    # ---- 7. DBC.TablesV → information_schema.tables ----
    if re.search(r'\bDBC\.TablesV\b', s, re.IGNORECASE):
        s = re.sub(r'\bDBC\.TablesV\b', 'information_schema.tables',
                   s, flags=re.IGNORECASE)
        # DatabaseName = 'SCHEMA' → lower(table_schema) = 'schema'
        s = re.sub(
            r"\bDatabaseName\s*=\s*'([^']*)'",
            lambda m: f"lower(table_schema) = '{m.group(1).lower()}'",
            s, flags=re.IGNORECASE
        )
        # TableName = 'TABLE' → lower(table_name) = 'table'
        s = re.sub(
            r"\bTableName\s*=\s*'([^']*)'",
            lambda m: f"lower(table_name) = '{m.group(1).lower()}'",
            s, flags=re.IGNORECASE
        )

    # ---- 8. Limpiar artefactos de espaciado ----
    s = re.sub(r'[ \t]{2,}', ' ', s)
    s = re.sub(r'\n{3,}', '\n\n', s)

    return s.strip()


def _transform_current_date_outside_strings(sql: str) -> str:
    """
    Reemplaza CURRENT_DATE - N y CURRENT_DATE (sin aritmética)
    por expresiones YYYYMMDD en PostgreSQL, ÚNICAMENTE fuera de
    literales de string (entre comillas simples).

    Teradata:   CURRENT_DATE - 20
    PostgreSQL: to_char((CURRENT_DATE - INTERVAL '20 days'), 'YYYYMMDD')::INT

    Teradata:   CURRENT_DATE (solo)
    PostgreSQL: to_char(CURRENT_DATE, 'YYYYMMDD')::INT
    """
    # Dividir por comillas simples: índices pares = fuera de string
    parts = sql.split("'")
    result = []

    for i, part in enumerate(parts):
        if i % 2 == 0:
            # Fuera de literal de string → aplicar transformaciones
            # Primero CURRENT_DATE - N (con número)
            part = re.sub(
                r'\bCURRENT_DATE\s*-\s*(\d+)',
                lambda m: (
                    f"to_char((CURRENT_DATE - INTERVAL '{m.group(1)} days'), 'YYYYMMDD')::INT"
                ),
                part, flags=re.IGNORECASE
            )
            # Luego CURRENT_DATE sin aritmética (que no vaya seguido de - o +)
            part = re.sub(
                r'\bCURRENT_DATE\b(?!\s*[+\-])',
                "to_char(CURRENT_DATE, 'YYYYMMDD')::INT",
                part, flags=re.IGNORECASE
            )
        result.append(part)

    return "'".join(result)
