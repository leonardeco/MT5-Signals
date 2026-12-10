"""Diagnóstico de instalación: ¿está esta máquina (PC o VPS) lista para que el bot opere solo?

No abre otra conexión con MetaTrader (eso cuelga el escáner): lee el /status del motor, motor.env (sin mostrar
secretos), la tarea de Windows, el latido y la última copia de la base de datos.

Uso:  python diagnostico.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent
OK, WARN, FAIL = "OK", "AVISO", "FALLO"
ICON = {OK: "✅", WARN: "⚠️ ", FAIL: "❌"}


def evaluate(status: Optional[dict], env: dict, task_installed: Optional[bool], heartbeat_age: Optional[float],
             last_backup_days: Optional[int]) -> list[tuple[str, str]]:
    """Lista de (nivel, mensaje con la solución). Pura: se prueba en tests/test_diagnostico.py."""
    out: list[tuple[str, str]] = []
    add = out.append

    if task_installed is True:
        add((OK, "Tarea de Windows instalada: el motor arranca solo al iniciar sesión."))
    elif task_installed is False:
        add((FAIL, "Falta la tarea de Windows: ejecuta  .\\servicio_motor.ps1 instalar"))

    if status is None:
        add((FAIL, "El motor no responde en 127.0.0.1:8765: .\\servicio_motor.ps1 estado  y revisa logs\\vigilante.log"))
        return out
    add((OK, f"Motor en marcha (versión {status.get('version', '?')})."))

    if heartbeat_age is None:
        add((WARN, "Sin archivo de latido (logs\\latido.json): ¿el motor corre sin el vigilante?"))
    elif heartbeat_age > 180:
        add((FAIL, f"Último latido hace {heartbeat_age:.0f} s: el escáner está colgado o parado."))
    else:
        add((OK, f"Latido del escáner al día ({heartbeat_age:.0f} s)."))

    if not status.get("mt5_connected"):
        add((FAIL, f"MetaTrader 5 desconectado: {status.get('mt5_status') or 'abre MT5 e inicia sesión'}"))
        return out
    acc = status.get("account_check") or {}
    if acc.get("known"):
        add((OK if acc.get("demo") else WARN,
             f"Cuenta {acc.get('login')} {'DEMO' if acc.get('demo') else 'REAL'}"
             + (", de cobertura (hedge)." if acc.get("hedging") else ", NETTING: los planes van en una sola orden.")))
    if not acc.get("algo_trading"):
        add((FAIL, "«Algo Trading» apagado en MetaTrader: el bot no puede enviar órdenes (botón de la barra superior)."))
    else:
        add((OK, "«Algo Trading» encendido."))
    g = acc.get("guardian") or {}
    if g.get("alive"):
        add((OK, "EA Guardián activo" + (" · KILL SWITCH ACTIVO" if g.get("locked") else "") + "."))
    else:
        add((WARN, "EA Guardián no activo: .\\mql5\\instalar_guardian.ps1 y adjúntalo a un gráfico (guía de uso)."))

    if env.get("telegram"):
        add((OK, "Telegram configurado." if status.get("telegram") else
             "Telegram en motor.env, pero el motor no lo cargó: reinícialo."))
    else:
        add((WARN, "Sin avisos por Telegram: TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID en motor.env (guía de uso)."))

    stages = status.get("strategies") or {}
    sending = [k for k, v in stages.items() if v != "SOMBRA"]
    if status.get("autotrading") and sending:
        add((OK, "Operando solo: " + ", ".join(f"{k} en {stages[k]}" for k in sending)
             + (" · ⏸️ EN PAUSA (/reanudar)" if status.get("paused") else "") + "."))
    else:
        add((WARN, "El bot no opera solo: " + ("auto-trading apagado" if not status.get("autotrading")
                                                else "todas las estrategias en sombra") + "."))
    if not acc.get("demo") and acc.get("known") and not env.get("allow_real"):
        add((WARN, "Cuenta real sin MT5_ALLOW_REAL: no se envía ninguna orden automática (es lo esperado)."))

    if last_backup_days is None:
        add((WARN, "Aún no hay copia de la base de datos (copias\\): se hace sola una vez al día."))
    elif last_backup_days > 1:
        add((WARN, f"La última copia de la base de datos es de hace {last_backup_days} días."))
    else:
        add((OK, "Copia diaria de la base de datos al día."))
    return out


# ---------------------------------------------------------------- recogida (efectos laterales)

def read_env() -> dict:
    from engine_auth import load_env_file
    env: dict = {}
    load_env_file(environ=env)
    return {"telegram": bool(env.get("TELEGRAM_BOT_TOKEN") and env.get("TELEGRAM_CHAT_ID")),
            "allow_real": env.get("MT5_ALLOW_REAL", "").strip().lower() in ("1", "true", "si", "sí", "yes"),
            "read_token": env.get("MT5_TOKEN_LECTURA") or env.get("MT5_TOKEN_OPERAR") or ""}


def fetch_status(token: str) -> Optional[dict]:
    headers = {"Origin": "http://localhost:5180"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        req = urllib.request.Request("http://127.0.0.1:8765/status", headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:  # noqa: BLE001
        return None


def task_installed() -> Optional[bool]:
    if os.name != "nt":
        return None
    try:
        r = subprocess.run(["schtasks", "/query", "/tn", "MT5 Senales Motor"], capture_output=True, timeout=20)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return None


def heartbeat_age() -> Optional[float]:
    try:
        return time.time() - json.loads((ROOT / "logs" / "latido.json").read_text(encoding="utf-8"))["ts"]
    except (OSError, ValueError, KeyError):
        return None


def last_backup_days() -> Optional[int]:
    copies = sorted((ROOT / "copias").glob("quant_terminal_*.db"))
    if not copies:
        return None
    return int((time.time() - copies[-1].stat().st_mtime) // 86400)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass
    env = read_env()
    results = evaluate(fetch_status(env["read_token"]), env, task_installed(), heartbeat_age(), last_backup_days())
    print("Diagnóstico de MT5 Señales\n")
    for level, msg in results:
        print(f"{ICON[level]} {msg}")
    fails = sum(1 for lv, _ in results if lv == FAIL)
    print(f"\n{'Todo listo.' if not fails else f'{fails} problema(s) que impiden operar solo.'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
