"""Vigilante del motor de MT5 Señales (adaptado de worker/watchdog.py de BOT-IQ).

Lanza el motor (`uvicorn main:app` en 127.0.0.1:8765) como proceso hijo y:
- lo REINICIA si termina (caída) o si su latido (`logs/latido.json`) deja de actualizarse (cuelgue), con una
  espera creciente entre reinicios;
- si hay más de MAX_RESTARTS_PER_HOUR reinicios en una hora, se RINDE: deja el auto-trading apagado en la base de
  datos y termina, para no entrar en un bucle que opere a medias;
- si otro motor ya ocupa el puerto (por ejemplo, abierto con start_terminal.bat), espera sin lanzar otro;
- avisa si MT5 lleva mucho tiempo desconectado;
- se detiene de forma ordenada al aparecer `logs/.detener_vigilante` (lo crea servicio_motor.ps1 detener).

Las alertas van al log (logs/vigilante.log) y, con TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID en motor.env, a Telegram.

Uso:  python vigilante.py            (con consola)
      pythonw vigilante.py           (oculto; así lo lanza la tarea de Windows)
"""
from __future__ import annotations

import logging
import os
import sqlite3
import subprocess
import sys
import threading
import time
from collections import deque
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Deque, Optional

import alertas
import bot_runtime
from engine_auth import load_env_file

ROOT = bot_runtime.ROOT
LOG_DIR = bot_runtime.LOG_DIR
DB_PATH = ROOT / "quant_terminal.db"
STOP_VIGILANTE_FILE = LOG_DIR / ".detener_vigilante"
VIGILANTE_LOCK_PORT = int(os.environ.get("VIGILANTE_LOCK_PORT", "47842"))
API_PORT = int(os.environ.get("MOTOR_API_PORT", "8765"))

STALE_SECONDS = float(os.environ.get("VIGILANTE_STALE_SECONDS", "180"))
MAX_RESTARTS_PER_HOUR = int(os.environ.get("VIGILANTE_MAX_RESTARTS", "10"))
STARTUP_GRACE_SECONDS = 120  # importar pandas, abrir la base de datos y conectar con MT5 puede tardar
MT5_DOWN_ALERT_SECONDS = 600
CHECK_EVERY_SECONDS = 5
STOP_TIMEOUT_SECONDS = 30
OTHER_MOTOR_RECHECK_SECONDS = 30
SUSPEND_GAP_SECONDS = 4 * CHECK_EVERY_SECONDS   # un bucle normal tarda ~5 s: más es que el PC estuvo suspendido
RESUME_GRACE_SECONDS = 120   # tras despertar, el motor necesita unos segundos para volver a escribir su latido
BACKOFF_SECONDS = (5, 10, 20, 40, 80, 120)

for _stream in (sys.stdout, sys.stderr):  # consola cp1252: sin esto un emoji tumbaría el hilo del log
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, ValueError):
        pass

logger = logging.getLogger("VIGILANTE")
motor_log = logging.getLogger("MOTOR")
_notifier: Optional[alertas.Notifier] = None


def setup_logging() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s [%(name)s] %(message)s")
    for name, file in (("VIGILANTE", "vigilante.log"), ("MOTOR", "motor.log")):
        lg = logging.getLogger(name)
        lg.setLevel(logging.INFO)
        lg.propagate = False
        fh = RotatingFileHandler(LOG_DIR / file, maxBytes=5_000_000, backupCount=5, encoding="utf-8")
        fh.setFormatter(fmt)
        lg.addHandler(fh)
        if sys.stdout is not None:  # con pythonw.exe no hay consola
            sh = logging.StreamHandler(sys.stdout)
            sh.setFormatter(fmt)
            lg.addHandler(sh)
    # Errores de envío a Telegram al mismo log. Los avisos en sí ya los registra alert(): sin duplicarlos.
    tg = logging.getLogger("alertas")
    tg.setLevel(logging.ERROR)
    tg.propagate = False
    for h in logging.getLogger("VIGILANTE").handlers:
        tg.addHandler(h)


def alert(text: str) -> None:
    """Punto único de alertas: al log y, si está configurado, a Telegram (síncrono: puede terminar justo después)."""
    logger.warning("ALERTA: %s", text)
    if _notifier is not None and _notifier.enabled:
        _notifier.send_now(f"🛡️ Vigilante: {text}")


# ---------------------------------------------------------------- política de reinicios (pura, con tests)

class RestartPolicy:
    def __init__(self, max_per_hour: int = MAX_RESTARTS_PER_HOUR, backoff: tuple = BACKOFF_SECONDS):
        self.max_per_hour = max_per_hour
        self.backoff = backoff
        self.history: Deque[float] = deque()

    def record(self, now: float) -> None:
        self.history.append(now)
        while self.history and now - self.history[0] > 3600:
            self.history.popleft()

    def recent(self, now: float) -> int:
        return sum(1 for t in self.history if now - t <= 3600)

    def should_give_up(self, now: float) -> bool:
        return self.recent(now) > self.max_per_hour

    def delay(self, now: float) -> float:
        """Espera antes del próximo arranque: crece con los reinicios recientes."""
        n = self.recent(now)
        return float(self.backoff[min(max(n - 1, 0), len(self.backoff) - 1)]) if n else 0.0


def disable_autotrading(db_path: Path = DB_PATH) -> bool:
    """Deja el auto-trading apagado para el próximo arranque (tabla bot_settings del motor)."""
    try:
        with sqlite3.connect(db_path, timeout=10) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS bot_settings (key VARCHAR(40) PRIMARY KEY, value TEXT NOT NULL, updated_at DATETIME)"
            )
            conn.execute(
                "INSERT INTO bot_settings (key, value, updated_at) VALUES ('autotrading', 'false', datetime('now')) "
                "ON CONFLICT(key) DO UPDATE SET value = 'false', updated_at = datetime('now')"
            )
        return True
    except sqlite3.Error as e:
        logger.error("No se pudo apagar el auto-trading en la base de datos: %s", e)
        return False


# ---------------------------------------------------------------- proceso del motor

def python_console_exe() -> str:
    """El motor se lanza con python.exe aunque el vigilante corra con pythonw.exe (para tener stdout)."""
    exe = sys.executable
    if os.path.basename(exe).lower() == "pythonw.exe":
        candidate = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.exists(candidate):
            return candidate
    return exe


def start_motor() -> subprocess.Popen:
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1",
               MOTOR_HEARTBEAT_FILE=str(bot_runtime.HEARTBEAT_FILE))
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(
        [python_console_exe(), "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(API_PORT)],
        cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        creationflags=flags, encoding="utf-8", errors="replace",
    )
    threading.Thread(target=_pipe_to_log, args=(proc,), daemon=True).start()
    logger.info("Motor arrancado (pid %s).", proc.pid)
    return proc


def _pipe_to_log(proc: subprocess.Popen) -> None:
    assert proc.stdout is not None
    for line in proc.stdout:
        line = line.rstrip()
        if line:
            motor_log.info(line)


def stop_motor(proc: subprocess.Popen, reason: str) -> None:
    """Primero pide una parada ordenada (el escáner la ve entre dos vueltas); si no responde, la fuerza."""
    if proc.poll() is not None:
        return
    logger.info("Deteniendo el motor: %s", reason)
    bot_runtime.STOP_MOTOR_FILE.parent.mkdir(parents=True, exist_ok=True)
    bot_runtime.STOP_MOTOR_FILE.touch()
    try:
        proc.wait(timeout=STOP_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        logger.warning("El motor no se detuvo en %s s: se fuerza el cierre.", STOP_TIMEOUT_SECONDS)
        proc.kill()
        proc.wait(timeout=10)
    finally:
        bot_runtime.clear_stop_request()


def kill_motor(proc: subprocess.Popen) -> None:
    """Un motor colgado no atiende la parada ordenada: se cierra a la fuerza."""
    if proc.poll() is None:
        proc.kill()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass


# ---------------------------------------------------------------- bucle

def run() -> int:
    global _notifier
    setup_logging()
    load_env_file()  # motor.env: claves y Telegram (el motor lo lee por su cuenta)
    _notifier = alertas.notifier_from_env()
    lock = bot_runtime.acquire_instance_lock(VIGILANTE_LOCK_PORT)
    if lock is None:
        logger.info("Ya hay un vigilante en marcha (puerto %s). Este termina.", VIGILANTE_LOCK_PORT)
        return 0
    try:
        STOP_VIGILANTE_FILE.unlink()
    except OSError:
        pass
    logger.info("Vigilante en marcha en %s. Latido tolerado: %.0f s. Máximo %s reinicios por hora.",
                ROOT, STALE_SECONDS, MAX_RESTARTS_PER_HOUR)

    policy = RestartPolicy()
    proc: Optional[subprocess.Popen] = None
    started_at = 0.0
    next_start = 0.0
    waiting_other = False
    mt5_down_since: Optional[float] = None
    mt5_alerted = False
    last_tick: Optional[float] = None
    resume_grace_until = 0.0
    try:
        while True:
            now = time.time()
            gap = bot_runtime.suspend_gap(now, last_tick, SUSPEND_GAP_SECONDS)
            last_tick = now
            if gap:
                # El PC estuvo suspendido (o congelado): el latido viejo no significa que el motor esté colgado
                resume_grace_until = now + RESUME_GRACE_SECONDS
                logger.info("El PC estuvo suspendido ~%.0f min: no se reinicia el motor por el latido viejo.", gap / 60)
            if STOP_VIGILANTE_FILE.exists():
                if proc:
                    stop_motor(proc, "parada solicitada")
                STOP_VIGILANTE_FILE.unlink(missing_ok=True)
                logger.info("Vigilante detenido.")
                return 0

            if proc is None:
                if now < next_start:
                    time.sleep(CHECK_EVERY_SECONDS)
                    continue
                if bot_runtime.port_in_use(bot_runtime.MOTOR_LOCK_PORT) or bot_runtime.port_in_use(API_PORT):
                    if not waiting_other:
                        alert("Otro motor ya corre en este PC (por ejemplo, start_terminal.bat). El vigilante espera "
                              "sin lanzar un segundo motor.")
                        waiting_other = True
                    next_start = now + OTHER_MOTOR_RECHECK_SECONDS
                    continue
                waiting_other = False
                proc = start_motor()
                started_at = time.time()
                mt5_down_since, mt5_alerted = None, False
                time.sleep(CHECK_EVERY_SECONDS)
                continue

            code = proc.poll()
            overdue = bot_runtime.heartbeat_overdue(bot_runtime.read_heartbeat(), started_at, now,
                                                    STALE_SECONDS, STARTUP_GRACE_SECONDS)
            problem = None
            if code is not None:
                problem = f"el motor terminó (código {code})"
            elif overdue > 0 and now >= resume_grace_until:
                problem = f"el motor no da señales desde hace {overdue + STALE_SECONDS:.0f} s (colgado)"
                kill_motor(proc)

            if problem:
                proc = None
                if code == 0:
                    # Recarga ordenada (.detener_motor): no es una caída y no molesta por Telegram
                    logger.info("Recarga ordenada del motor completada (código 0). Relanzando en 1 s.")
                    next_start = now + 1.0
                    continue
                policy.record(now)
                if policy.should_give_up(now):
                    disable_autotrading()
                    alert(f"{problem}. Más de {MAX_RESTARTS_PER_HOUR} reinicios en una hora: el vigilante se rinde y "
                          "deja el auto-trading APAGADO. Revisa logs/motor.log.")
                    return 2
                wait = policy.delay(now)
                logger.warning("%s. Reinicio %s de esta hora en %.0f s.", problem, policy.recent(now), wait)
                # Solo avisar a Telegram si el problema se repite (>= 3 caídas en la hora), no por un hipo aislado
                if policy.recent(now) >= 3:
                    alert(f"{problem}. Reinicio {policy.recent(now)} de esta hora en {wait:.0f} s.")
                next_start = now + wait
                continue

            hb = bot_runtime.read_heartbeat()
            if hb and float(hb.get("ts", 0)) >= started_at:
                if hb.get("mt5_connected") is False:
                    mt5_down_since = mt5_down_since or now
                    if not mt5_alerted and now - mt5_down_since > MT5_DOWN_ALERT_SECONDS:
                        alert(f"MetaTrader 5 lleva más de {MT5_DOWN_ALERT_SECONDS // 60} min desconectado o sin sesión.")
                        mt5_alerted = True
                elif hb.get("mt5_connected"):
                    if mt5_alerted:
                        alert("MetaTrader 5 vuelve a estar conectado.")
                    mt5_down_since, mt5_alerted = None, False
            time.sleep(CHECK_EVERY_SECONDS)
    finally:
        if proc and proc.poll() is None:
            stop_motor(proc, "el vigilante termina")
        lock.close()


if __name__ == "__main__":
    sys.exit(run())
