"""Piezas del funcionamiento desatendido, compartidas por el motor (main.py) y el vigilante (vigilante.py).

- Latido: el bucle del escáner escribe `logs/latido.json` en cada vuelta. Si deja de actualizarse, el vigilante
  sabe que el motor está colgado aunque el proceso siga vivo. Antes de un cálculo largo y legítimo (backtest,
  prueba a futuro), el motor pide una prórroga con `grace_seconds`.
- Bloqueo de instancia: un puerto local reservado mientras el proceso vive. Se toma ANTES de conectar con MT5,
  porque uvicorn arranca el escáner antes de ocupar su puerto HTTP y un segundo motor llegaría a operar.
- Parada ordenada: el vigilante crea `logs/.detener_motor`; el escáner lo ve entre dos vueltas (nunca a mitad de
  una orden) y pide a uvicorn que cierre.
- Chequeo de cuenta: demo o real, cobertura o netting, y si el botón «Algo Trading» del terminal está encendido.
"""
from __future__ import annotations

import json
import os
import socket
import time
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent
LOG_DIR = Path(os.environ.get("MOTOR_LOG_DIR") or ROOT / "logs")
HEARTBEAT_FILE = Path(os.environ.get("MOTOR_HEARTBEAT_FILE") or LOG_DIR / "latido.json")
STOP_MOTOR_FILE = LOG_DIR / ".detener_motor"
MOTOR_LOCK_PORT = int(os.environ.get("MOTOR_LOCK_PORT", "47841"))

# Cálculos largos que bloquean el escáner a propósito (MT5 no admite llamadas desde dos hilos)
LONG_TASK_GRACE_SECONDS = 900


# ---------------------------------------------------------------- latido

def write_heartbeat(path: Path = HEARTBEAT_FILE, *, grace_seconds: float = 0.0, mt5_connected: Optional[bool] = None,
                    now: Optional[float] = None) -> None:
    """Escritura atómica (archivo temporal + reemplazo): el vigilante nunca lee un JSON a medias."""
    now = time.time() if now is None else now
    data = {"ts": now, "grace_until": now + max(0.0, grace_seconds), "pid": os.getpid(), "mt5_connected": mt5_connected}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:
        print(f"[Latido] No se pudo escribir: {e}")


def read_heartbeat(path: Path = HEARTBEAT_FILE) -> Optional[dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def heartbeat_overdue(hb: Optional[dict], started_at: float, now: float, stale_seconds: float,
                      startup_grace: float) -> float:
    """Segundos de retraso más allá de lo tolerado; > 0 significa colgado.

    Un latido anterior al arranque del proceso actual no cuenta (es del motor anterior): hasta que llegue el
    primero, el plazo es el arranque más `startup_grace`.
    """
    if not hb or float(hb.get("ts", 0)) < started_at:
        last_sign = started_at + startup_grace
    else:
        last_sign = max(float(hb.get("ts", 0)), float(hb.get("grace_until", 0)))
    return now - last_sign - stale_seconds


# ---------------------------------------------------------------- una sola instancia

def acquire_instance_lock(port: int = MOTOR_LOCK_PORT) -> Optional[socket.socket]:
    """Devuelve el socket reservado (hay que mantenerlo vivo) o None si otro proceso ya tiene el puerto.

    En Windows, SO_EXCLUSIVEADDRUSE impide que un segundo proceso comparta el puerto.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        sock.bind(("127.0.0.1", port))
        sock.listen(1)
        return sock
    except OSError:
        sock.close()
        return None


def port_in_use(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


# ---------------------------------------------------------------- parada ordenada

def stop_requested(path: Path = STOP_MOTOR_FILE) -> bool:
    return path.exists()


def clear_stop_request(path: Path = STOP_MOTOR_FILE) -> None:
    try:
        path.unlink()
    except OSError:
        pass


# ---------------------------------------------------------------- cuenta

def account_check(account: Any, terminal: Any, mt5_module: Any) -> dict:
    """Qué permite la cuenta conectada. Sin datos de MT5 asume lo más restrictivo.

    - split_allowed: en netting, dos órdenes del mismo símbolo se fusionan en UNA posición; las patas TP1/TP2
      dejarían de existir. Ahí el plan va en una sola orden y la app hace el parcial.
    - algo_trading: con el botón «Algo Trading» apagado, MT5 rechaza toda orden enviada desde Python (10027).
    """
    if account is None or terminal is None:
        return {"known": False, "login": None, "demo": None, "hedging": None, "algo_trading": False,
                "split_allowed": False, "warnings": ["Sin datos de la cuenta: no se envían órdenes automáticas."]}
    demo = account.trade_mode == mt5_module.ACCOUNT_TRADE_MODE_DEMO
    hedging = account.margin_mode == mt5_module.ACCOUNT_MARGIN_MODE_RETAIL_HEDGING
    algo = bool(terminal.trade_allowed) and bool(getattr(account, "trade_expert", True))
    warnings = []
    if not hedging:
        warnings.append("Cuenta netting: los planes van en una sola orden (sin patas TP1/TP2 en el broker).")
    if not algo:
        warnings.append("«Algo Trading» está apagado en MetaTrader: el bot no puede enviar órdenes.")
    if not demo:
        warnings.append("Cuenta REAL conectada.")
    return {"known": True, "login": account.login, "demo": demo, "hedging": hedging, "algo_trading": algo,
            "split_allowed": hedging, "warnings": warnings}


# ---------------------------------------------------------------- copia diaria de la base de datos

BACKUP_DIR = ROOT / "copias"
BACKUP_KEEP = 14


def backup_database(src: Path, dest_dir: Path = BACKUP_DIR, day: Optional[str] = None,
                    keep: int = BACKUP_KEEP) -> Optional[Path]:
    """Copia en caliente con la API de copia de SQLite (coherente aunque el motor esté escribiendo).
    Una por día (quant_terminal_AAAA-MM-DD.db); conserva las `keep` más recientes."""
    import sqlite3
    from datetime import date as _date
    if not src.exists():
        return None
    day = day or _date.today().isoformat()
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{src.stem}_{day}.db"
    # Cierre explícito: `with sqlite3.connect()` no cierra, y en Windows un archivo abierto no se puede borrar
    source, target = sqlite3.connect(src), sqlite3.connect(dest)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    copies = sorted(dest_dir.glob(f"{src.stem}_*.db"))
    for old in copies[:-keep] if keep > 0 else []:
        try:
            old.unlink()
        except OSError:
            pass
    return dest


# ---------------------------------------------------------------- piezas de la revisión del 15-dic-2026

class DownWatcher:
    """Avisa cuando algo lleva caído más de `grace` segundos, lo repite cada `repeat` y avisa al recuperarse.

    update(alive, now) devuelve "caido", "recuperado" o None. No avisa por caídas breves (un reinicio de MetaTrader
    recarga el EA en menos de un minuto)."""

    def __init__(self, grace: float = 600.0, repeat: float = 6 * 3600.0):
        self.grace, self.repeat = grace, repeat
        self.down_since: Optional[float] = None
        self.alerted_at: Optional[float] = None

    def minutes_down(self, now: float) -> float:
        return 0.0 if self.down_since is None else (now - self.down_since) / 60.0

    def update(self, alive: bool, now: float) -> Optional[str]:
        if alive:
            was_alerted = self.alerted_at is not None
            self.down_since = self.alerted_at = None
            return "recuperado" if was_alerted else None
        if self.down_since is None:
            self.down_since = now
        if now - self.down_since >= self.grace and (self.alerted_at is None or now - self.alerted_at >= self.repeat):
            self.alerted_at = now
            return "caido"
        return None


def suspend_gap(now: float, last_tick: Optional[float], threshold: float) -> float:
    """Segundos que el proceso estuvo sin ejecutarse (PC suspendido o congelado). 0 si el bucle va con normalidad."""
    if last_tick is None:
        return 0.0
    gap = now - last_tick
    return gap if gap > threshold else 0.0


def estimate_server_offset_hours(tick_times: list[float], now: float, previous: Optional[int] = None) -> Optional[int]:
    """Desfase horario del servidor del broker respecto a UTC, en horas enteras, a partir de la hora de varios ticks.

    MT5 entrega todas las horas como «hora del servidor codificada como UTC» (en MetaQuotes-Demo, UTC+2 o +3). Solo
    sirve un tick FRESCO: tick.time − hora actual cae a segundos de un número entero de horas. Con el mercado cerrado
    los ticks son viejos y el resultado no es fiable, así que se exige que al menos dos símbolos coincidan y, si no,
    se devuelve `previous` (el último valor bueno)."""
    votes: dict[int, int] = {}
    for t in tick_times:
        if not t:
            continue
        raw = t - now
        hours = round(raw / 3600)
        if abs(raw - hours * 3600) <= 90 and -12 <= hours <= 14:
            votes[hours] = votes.get(hours, 0) + 1
    best = max(votes.items(), key=lambda kv: kv[1], default=None)
    return best[0] if best and best[1] >= 2 else previous


def server_epoch_to_utc(epoch: float, offset_hours: int):
    """Hora de MT5 (servidor codificada como UTC) → datetime UTC sin zona, como guarda la bitácora."""
    from datetime import datetime, timedelta, timezone
    return datetime.fromtimestamp(epoch, timezone.utc).replace(tzinfo=None) - timedelta(hours=offset_hours)
