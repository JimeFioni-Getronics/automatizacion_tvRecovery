"""
app.py — Mock de la API REST de BMC Control-M Automation API
============================================================
Simula los endpoints que controlm_client.py necesita:

  POST /automation-api/session/login
  POST /automation-api/run/job
  GET  /automation-api/run/jobs/status
  POST /automation-api/session/logout

El job "completa" exitosamente después de JOB_DURATION_SECONDS segundos
(configurable por env var, default 5s). Esto permite probar el polling
sin esperar el tiempo real de DataStage.

Uso: activar con mock_mode: false en config.yaml y apuntar a localhost:8443
"""

import os
import uuid
import time
import threading
import logging
from datetime import datetime
from flask import Flask, request, jsonify

app = Flask(__name__)
logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

# Configuración
VALID_USER     = os.environ.get("CONTROLM_USER",     "ctmadmin")
VALID_PASSWORD = os.environ.get("CONTROLM_PASSWORD",  "ctm_mock_pass_2024")
JOB_DURATION   = int(os.environ.get("JOB_DURATION_SECONDS", "5"))

# Estado en memoria (suficiente para pruebas locales)
active_tokens: dict[str, str] = {}   # token → username
job_registry:  dict[str, dict] = {}  # run_id → job_info


# ============================================================
# Helpers
# ============================================================

def require_token(f):
    """Decorador: valida el Bearer token en el header Authorization."""
    from functools import wraps
    @wraps(f)
    def decorated(*args, **kwargs):
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return jsonify({"error": "Authorization header requerido"}), 401
        token = auth.split(" ", 1)[1]
        if token not in active_tokens:
            return jsonify({"error": "Token inválido o expirado"}), 401
        return f(*args, **kwargs)
    return decorated


def simulate_job_completion(run_id: str, duration: int):
    """Simula la ejecución del job en background. Después de 'duration' seg marca como OK."""
    def _run():
        logger.info(f"[JOB {run_id}] Iniciando simulación (duración: {duration}s)...")
        time.sleep(duration)
        job_registry[run_id]["status"]   = "Ended OK"
        job_registry[run_id]["end_time"] = datetime.now().isoformat()
        logger.info(f"[JOB {run_id}] Completado exitosamente.")

    t = threading.Thread(target=_run, daemon=True)
    t.start()


# ============================================================
# Endpoints
# ============================================================

@app.route("/automation-api/session/login", methods=["POST"])
def login():
    """
    POST /automation-api/session/login
    Body: {"username": "ctmadmin", "password": "..."}
    Response: {"token": "...", "username": "ctmadmin"}
    """
    data     = request.get_json(silent=True) or {}
    username = data.get("username", "")
    password = data.get("password", "")

    logger.info(f"[LOGIN] Intento de login: usuario={username}")

    if username != VALID_USER or password != VALID_PASSWORD:
        logger.warning(f"[LOGIN] Credenciales incorrectas para {username}")
        return jsonify({"error": "Credenciales inválidas"}), 401

    token = str(uuid.uuid4())
    active_tokens[token] = username
    logger.info(f"[LOGIN] Login exitoso: {username} → token {token[:8]}...")
    return jsonify({"token": token, "username": username}), 200


@app.route("/automation-api/session/logout", methods=["POST"])
@require_token
def logout():
    """POST /automation-api/session/logout"""
    auth  = request.headers.get("Authorization", "")
    token = auth.split(" ", 1)[1] if " " in auth else ""
    user  = active_tokens.pop(token, "unknown")
    logger.info(f"[LOGOUT] {user} cerró sesión.")
    return jsonify({"message": "Logout exitoso"}), 200


@app.route("/automation-api/run/job", methods=["POST"])
@require_token
def run_job():
    """
    POST /automation-api/run/job
    Body: {"jobName": "HDP_GVP_D_QG", "ctm": "CTMDS01", ...}
    Response: {"runId": "...", "jobId": "..."}
    """
    data     = request.get_json(silent=True) or {}
    job_name = data.get("jobName", data.get("job_name", "UNKNOWN"))
    server   = data.get("ctm", data.get("server", "CTMDS01"))

    run_id = f"RUN_{str(uuid.uuid4())[:8].upper()}"
    job_id = f"JOB_{str(uuid.uuid4())[:6].upper()}"

    job_registry[run_id] = {
        "run_id":     run_id,
        "job_id":     job_id,
        "job_name":   job_name,
        "server":     server,
        "status":     "Executing",
        "start_time": datetime.now().isoformat(),
        "end_time":   None,
    }

    logger.info(f"[RUN JOB] Job={job_name} | runId={run_id} | server={server}")
    simulate_job_completion(run_id, JOB_DURATION)

    return jsonify({"runId": run_id, "jobId": job_id}), 200


@app.route("/automation-api/run/jobs/status", methods=["GET"])
@require_token
def jobs_status():
    """
    GET /automation-api/run/jobs/status?runId=RUN_XXXXXXXX
    Response: {"statuses": [{"jobId": "...", "name": "...", "status": "Ended OK", ...}]}
    """
    run_id = request.args.get("runId", "")

    if not run_id:
        return jsonify({"error": "Parámetro 'runId' requerido"}), 400

    if run_id not in job_registry:
        return jsonify({"error": f"runId {run_id} no encontrado"}), 404

    job = job_registry[run_id]
    logger.info(f"[STATUS] runId={run_id} → status={job['status']}")

    return jsonify({
        "statuses": [{
            "jobId":     job["job_id"],
            "name":      job["job_name"],
            "ctm":       job["server"],
            "status":    job["status"],
            "startTime": job["start_time"],
            "endTime":   job["end_time"],
        }]
    }), 200


@app.route("/automation-api/run/jobs/status/<run_id>", methods=["GET"])
@require_token
def jobs_status_by_path(run_id: str):
    """Alias con run_id en el path (variante de la API)."""
    request.args = request.args.copy()
    if run_id not in job_registry:
        return jsonify({"error": f"runId {run_id} no encontrado"}), 404
    job = job_registry[run_id]
    logger.info(f"[STATUS] runId={run_id} → status={job['status']}")
    return jsonify({
        "statuses": [{
            "jobId":     job["job_id"],
            "name":      job["job_name"],
            "ctm":       job["server"],
            "status":    job["status"],
            "startTime": job["start_time"],
            "endTime":   job["end_time"],
        }]
    }), 200


@app.route("/automation-api/health", methods=["GET"])
def health():
    """Health check endpoint."""
    return jsonify({
        "status":       "ok",
        "service":      "ControlM Mock API",
        "active_jobs":  len([j for j in job_registry.values() if j["status"] == "Executing"]),
        "total_jobs":   len(job_registry),
    }), 200


@app.route("/", methods=["GET"])
def index():
    return jsonify({
        "service":   "ControlM Automation API Mock",
        "version":   "1.0 (simulación tv_recovery)",
        "endpoints": [
            "POST /automation-api/session/login",
            "POST /automation-api/session/logout",
            "POST /automation-api/run/job",
            "GET  /automation-api/run/jobs/status?runId=...",
            "GET  /automation-api/health",
        ]
    }), 200


if __name__ == "__main__":
    logger.info("=== ControlM Mock API iniciando en puerto 8443 ===")
    logger.info(f"Usuario válido: {VALID_USER}")
    logger.info(f"Duración simulada de jobs: {JOB_DURATION}s")
    app.run(host="0.0.0.0", port=8443, debug=False)
