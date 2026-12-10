"""EA Guardián (mql5/GuardianSenales.mq5): contrato con el motor y lógica espejo en Python.

El Guardián vive dentro de MetaTrader y SOLO protege; nunca abre operaciones. Solo toca posiciones con el
MAGIC_NUMBER del bot. Ver docs/adr/0001-bot-python-mas-ea-guardian.md.

Se comunican por archivos de la carpeta común de MetaTrader (<commondata_path>/Files), la única que un EA puede leer
fuera de su terminal:
- mt5senales_latido.txt          el motor escribe su hora (unix, UTC) en cada vuelta del escáner;
- mt5senales_guardian.txt        el EA escribe su estado cada segundo (JSON de una línea);
- mt5senales_guardian_reset.txt  el motor pide al EA que quite su kill switch (tras /risk/reset en el panel).

Las funciones puras de este módulo describen EXACTAMENTE las decisiones del EA. Si cambia una, cambia la otra en el
mismo commit (tests/test_guardian.py comprueba que las constantes coinciden con el .mq5).
"""
from __future__ import annotations

import json
import time
from datetime import date
from pathlib import Path
from typing import Optional

MAGIC_NUMBER = 202605
MAX_DAILY_LOSS_PCT = 3.0
SIBLING_WINDOW_SECONDS = 60          # las dos patas de un plan se abren con segundos de diferencia
HEARTBEAT_STALE_MINUTES = 10
GUARDIAN_ALIVE_SECONDS = 30
TP1_SUFFIX, TP2_SUFFIX = " TP1", " TP2"  # execution.send_plan_orders: f"{comment} TP1" / f"{comment} TP2"

HEARTBEAT_NAME = "mt5senales_latido.txt"
STATUS_NAME = "mt5senales_guardian.txt"
RESET_NAME = "mt5senales_guardian_reset.txt"

BUY, SELL = 0, 1  # POSITION_TYPE_BUY / POSITION_TYPE_SELL


# ---------------------------------------------------------------- lógica espejo del EA

def _is_bot(p: dict, magic: int) -> bool:
    return p.get("magic") == magic


def tp1_sibling_open(pos: dict, positions: list[dict], magic: int = MAGIC_NUMBER,
                     window: int = SIBLING_WINDOW_SECONDS) -> bool:
    """¿Sigue abierta la pata TP1 del mismo plan? Mismo magic, símbolo y sentido, comentario «… TP1» y abierta a
    menos de `window` segundos de la pata TP2."""
    for o in positions:
        if (o is not pos and _is_bot(o, magic) and o["symbol"] == pos["symbol"] and o["type"] == pos["type"]
                and str(o.get("comment", "")).endswith(TP1_SUFFIX) and abs(o["time"] - pos["time"]) <= window):
            return True
    return False


def at_or_beyond_breakeven(pos: dict) -> bool:
    if pos["type"] == BUY:
        return pos["sl"] >= pos["price_open"]
    return 0 < pos["sl"] <= pos["price_open"]


def in_profit(pos: dict) -> bool:
    return pos["price_current"] > pos["price_open"] if pos["type"] == BUY else pos["price_current"] < pos["price_open"]


def tp2_needs_breakeven(pos: dict, positions: list[dict], magic: int = MAGIC_NUMBER) -> bool:
    """Igual que QuantBotCopilot._breakeven_after_tp1_leg: pata TP2 sin su TP1 abierta, en beneficio y aún sin BE."""
    return (_is_bot(pos, magic) and str(pos.get("comment", "")).endswith(TP2_SUFFIX)
            and not tp1_sibling_open(pos, positions, magic) and in_profit(pos) and not at_or_beyond_breakeven(pos))


def kill_switch_hit(start_balance: float, equity: float, max_loss_pct: float = MAX_DAILY_LOSS_PCT) -> bool:
    """Igual que DailyKillSwitch.check_account_safety: pérdida del día sobre el balance de inicio ≥ el límite."""
    if start_balance <= 0:
        return False
    return (equity - start_balance) / start_balance * 100.0 <= -abs(max_loss_pct)


def heartbeat_stale(last_ts: Optional[float], now: float, minutes: int = HEARTBEAT_STALE_MINUTES) -> bool:
    """Sin archivo de latido no se actúa (el motor puede no haber arrancado nunca en este PC)."""
    return last_ts is not None and now - last_ts > minutes * 60


def stale_protect_needed(pos: dict, magic: int = MAGIC_NUMBER) -> bool:
    """Modo PROTEGER sin latido: posición del bot en beneficio y aún sin stop en breakeven."""
    return _is_bot(pos, magic) and in_profit(pos) and not at_or_beyond_breakeven(pos)


# ---------------------------------------------------------------- archivos compartidos (lado del motor)

def common_files_dir(terminal_info) -> Optional[Path]:
    path = getattr(terminal_info, "commondata_path", "") if terminal_info else ""
    return Path(path) / "Files" if path else None


_heartbeat_failing = False


def write_heartbeat(files_dir: Optional[Path], now: Optional[float] = None) -> bool:
    """Escritura directa (sin reemplazo atómico): el EA abre el archivo cada segundo y en Windows un reemplazo
    fallaría mientras lo lee. Si lee el archivo a medio escribir, ve 0 y lo ignora. Un fallo se registra una sola vez."""
    global _heartbeat_failing
    if files_dir is None:
        return False
    try:
        files_dir.mkdir(parents=True, exist_ok=True)
        (files_dir / HEARTBEAT_NAME).write_text(str(int(time.time() if now is None else now)), encoding="ascii")
        _heartbeat_failing = False
        return True
    except OSError as e:
        if not _heartbeat_failing:
            print(f"[Guardián] No se pudo escribir el latido para el EA: {e}")
        _heartbeat_failing = True
        return False


def read_status(files_dir: Optional[Path], now: Optional[float] = None) -> dict:
    """Estado que publica el EA. `alive` = escribió hace menos de GUARDIAN_ALIVE_SECONDS."""
    now = time.time() if now is None else now
    out = {"installed": False, "alive": False, "locked": False, "age_seconds": None, "last_action": ""}
    if files_dir is None:
        return out
    try:
        raw = (files_dir / STATUS_NAME).read_bytes()
    except OSError:
        return out
    try:
        text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8-sig")
        data = json.loads(text.strip())
    except (UnicodeDecodeError, ValueError):
        return {**out, "installed": True}
    age = now - float(data.get("ts", 0))
    return {"installed": True, "alive": age <= GUARDIAN_ALIVE_SECONDS, "locked": bool(data.get("lock")),
            "age_seconds": round(age), "last_action": str(data.get("ultima_accion", ""))}


def request_reset(files_dir: Optional[Path], today: Optional[date] = None) -> bool:
    """El EA quita su kill switch si el archivo tiene la fecha local de hoy (AAAAMMDD)."""
    if files_dir is None:
        return False
    try:
        files_dir.mkdir(parents=True, exist_ok=True)
        (files_dir / RESET_NAME).write_text((today or date.today()).strftime("%Y%m%d"), encoding="ascii")
        return True
    except OSError as e:
        print(f"[Guardián] No se pudo pedir el reinicio del kill switch al EA: {e}")
        return False
