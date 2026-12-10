"""Copia en la nube para ver el bot desde el celular (fase 8, constitución 7).

El motor ENVÍA; la nube nunca le pide nada salvo pausar o reanudar (decisión del 10-dic-2026). La fuente de verdad
sigue siendo el SQLite del PC: si se corta internet, el bot opera igual y la copia se pone al día en el siguiente envío.

- Historial (estado, operaciones, avisos, prueba a futuro) → POST /api/sync → Neon. Solo cuando algo cambia (como
  mucho cada MIN_GAP_SECONDS) y un pulso cada HEARTBEAT_SECONDS: así Neon puede dormirse y no se gastan las horas
  de cómputo del plan gratis.
- Pausa pedida desde la web → GET /api/command cada COMMAND_POLL_SECONDS (va en Blob, no despierta Neon).
- La clave del motor (sync_token.local, fuera de git) es distinta de la del celular: el celular no puede escribir.
- Todo corre en hilos propios: la red nunca frena el escáner.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

ROOT = Path(__file__).resolve().parent
TOKEN_PATH = ROOT / "sync_token.local"
CLOUD_BASE = os.environ.get("MT5_CLOUD_URL", "https://mt5-signals.vercel.app").rstrip("/")
MIN_GAP_SECONDS = 30
HEARTBEAT_SECONDS = 900
COMMAND_POLL_SECONDS = 60
MAX_EVENTS = 200
TRADES_SENT = 200


def iso(dt) -> Optional[str]:
    if dt is None:
        return None
    if isinstance(dt, (int, float)):
        return datetime.fromtimestamp(dt, timezone.utc).isoformat(timespec="seconds")
    return dt.isoformat(timespec="seconds") if dt.tzinfo else dt.replace(tzinfo=timezone.utc).isoformat(timespec="seconds")


def status_payload(market: dict, strategies: dict, now: Optional[float] = None) -> dict:
    """Lo justo para el celular, sin secretos ni la lista completa de señales."""
    acc = market.get("account") or {}
    risk = market.get("risk") or {}
    check = market.get("account_check") or {}
    return {
        "ts": iso(time.time() if now is None else now),
        "mt5_connected": bool(market.get("mt5_connected")),
        "account": {k: acc.get(k) for k in ("balance", "equity", "profit", "free_margin")},
        "risk": {k: risk.get(k) for k in ("daily_pnl_pct", "max_daily_loss_pct", "locked", "lock_reason")},
        "autotrading": bool(market.get("autotrading")),
        "paused": bool(market.get("paused")),
        "cuenta": {k: check.get(k) for k in ("login", "demo", "hedging", "algo_trading")},
        "guardian": (check.get("guardian") or {}).get("alive"),
        "verdict": (market.get("verdict") or {}).get("headline"),
        "positions": [{k: p.get(k) for k in ("symbol", "type", "volume", "price_open", "price_current", "sl", "tp",
                                              "profit", "is_breakeven")} for p in market.get("positions") or []],
        "signals": [{k: s.get(k) for k in ("symbol", "direction", "state", "score")} for s in market.get("signals") or []],
        "strategies": {name: {k: v.get(k) for k in ("name", "stage", "can_send", "send_reason", "live", "expected_r",
                                                     "symbols")} for name, v in (strategies or {}).items()},
    }


def trade_payload(t) -> dict:
    return {
        "ticket": t.ticket, "symbol": t.symbol, "direction": t.direction, "strategy": t.strategy or "MOTOR",
        "leg": t.leg, "group_id": t.group_id, "volume": t.volume_initial, "entry_price": t.entry_price,
        "close_price": t.close_price, "sl": t.sl_initial, "tp": t.tp_initial, "status": t.status,
        "profit": t.profit, "r_multiple": t.r_multiple, "open_time": iso(t.open_time), "close_time": iso(t.close_time),
    }


def load_token(path: Path = TOKEN_PATH) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


class CloudSync:
    def __init__(self, token: str, base: str = CLOUD_BASE, opener=urllib.request.urlopen,
                 clock: Callable[[], float] = time.time):
        self.token = token
        self.base = base
        self.opener = opener
        self.clock = clock
        self.events: deque = deque(maxlen=MAX_EVENTS)
        self.dirty = True          # al arrancar se envía el estado
        self.last_sync = 0.0
        self.last_poll = 0.0
        self.last_error: Optional[str] = None
        self._lock = threading.Lock()
        self._busy = False

    @property
    def enabled(self) -> bool:
        return bool(self.token)

    # -------------------------------------------------------------- qué enviar y cuándo

    def record_event(self, text: str, now: Optional[float] = None) -> None:
        with self._lock:
            self.events.append({"ts": iso(self.clock() if now is None else now), "text": text})
            self.dirty = True

    def mark_dirty(self) -> None:
        self.dirty = True

    def sync_due(self, now: Optional[float] = None) -> bool:
        now = self.clock() if now is None else now
        if not self.enabled or self._busy:
            return False
        gap = now - self.last_sync
        return (self.dirty and gap >= MIN_GAP_SECONDS) or gap >= HEARTBEAT_SECONDS

    def poll_due(self, now: Optional[float] = None) -> bool:
        now = self.clock() if now is None else now
        return self.enabled and now - self.last_poll >= COMMAND_POLL_SECONDS

    # -------------------------------------------------------------- HTTP

    def _request(self, method: str, path: str, body: Optional[dict] = None):
        data = json.dumps(body, default=str).encode("utf-8") if body is not None else None
        req = urllib.request.Request(f"{self.base}{path}", data=data, method=method, headers={
            "Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        with self.opener(req, timeout=15) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw.decode("utf-8")) if raw else None)

    def send(self, build_payload: Callable[[], dict]) -> bool:
        """Envía el historial. Los avisos solo se descartan si la nube confirmó que los recibió."""
        with self._lock:
            events = list(self.events)
            self.dirty = False
        try:
            payload = build_payload()
            payload["events"] = events
            status, _ = self._request("POST", "/api/sync", payload)
            ok = status == 200
        except Exception as e:  # noqa: BLE001 - sin red el bot sigue; se reintenta en el siguiente turno
            self.last_error = str(e).replace(self.token, "<CLAVE>")
            ok = False
        with self._lock:
            self.last_sync = self.clock()
            if ok:
                for _ in events:
                    if self.events and self.events[0] in events:
                        self.events.popleft()
                self.last_error = None
            else:
                self.dirty = True
        return ok

    def poll_command(self, apply: Callable[[str], str]) -> Optional[str]:
        """Si hay una orden de la web, la aplica (solo pausar/reanudar) y la confirma."""
        self.last_poll = self.clock()
        try:
            status, command = self._request("GET", "/api/command")
        except Exception as e:  # noqa: BLE001
            self.last_error = str(e).replace(self.token, "<CLAVE>")
            return None
        if status != 200 or not command or command.get("action") not in ("pausar", "reanudar"):
            return None
        result = apply(command["action"])
        try:
            self._request("DELETE", f"/api/command?id={int(command['id'])}")
        except Exception as e:  # noqa: BLE001 - la orden es idempotente: aplicarla dos veces no cambia nada
            self.last_error = str(e).replace(self.token, "<CLAVE>")
        self.mark_dirty()
        return result

    # -------------------------------------------------------------- en segundo plano

    def run_in_background(self, fn: Callable, *args) -> None:
        if self._busy:
            return
        self._busy = True

        def work():
            try:
                fn(*args)
            finally:
                self._busy = False
        threading.Thread(target=work, name="nube", daemon=True).start()


def from_env() -> CloudSync:
    return CloudSync(load_token())
