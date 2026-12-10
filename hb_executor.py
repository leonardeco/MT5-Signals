"""Ejecutor de H-B (momentum de 12 meses en D1) para la fase 4.

Reglas, idénticas a research/hipotesis/h_b.py (congelado, no se edita; se importan sus constantes):
- Rejilla fija de rebalanceo: k = LOOKBACK + m·HOLD sobre el historial D1 completo (research.data.download_rates,
  el mismo que usa la prueba a futuro). La entrada es la apertura de la sesión k+1 y la salida, HOLD sesiones
  después, que coincide con la entrada del periodo siguiente.
- Señal = cierre[k] / cierre[k − LOOKBACK] − 1 (compra si > 0, venta si < 0). Riesgo 1R = precio·σ·√HOLD, con
  σ = desviación de los retornos diarios de las VOL_WINDOW sesiones anteriores.

Diferencias con el backtest, decididas por el dueño el 10-dic-2026 y documentadas:
- Stop de emergencia en el broker a CATASTROPHIC_R (3R): casi nunca se toca, pero protege si el motor está apagado.
- La entrada y la salida se hacen en el primer escaneo desde ENTRY_HOUR_SERVER (01:00 del servidor), no en la
  apertura exacta: así se evita el spread del cambio de día.
- Si el motor estaba apagado el día de rebalanceo, NO entra tarde (sería otra estrategia); solo cierra lo vencido.

Las posiciones de H-B llevan el comentario «H-B AAAA-MM-DD» (fecha de entrada del periodo) y el magic del bot, así
que los kill switch (motor y EA Guardián) también las cubren.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Callable, Optional

import numpy as np

from research.hipotesis.h_b import HOLD, LOOKBACK, VOL_WINDOW

import estrategias

TAG = "H-B"
CATASTROPHIC_R = 3.0
ENTRY_HOUR_SERVER = 1
LAST_HOUR_SERVER = 22
RETRY_SECONDS = 600
BLOCKED_RECHECK_SECONDS = 300
BASE_RISK_PCT = 1.0


# ---------------------------------------------------------------- reglas puras

def rebalance_plan(closes: np.ndarray) -> Optional[dict]:
    """`closes`: cierres D1 YA CERRADOS (la última es la de ayer). Si hoy es día de rebalanceo devuelve
    {"direction": "BUY" | "SELL" | None, "sigma"}; si no, None."""
    c = np.asarray(closes, dtype=float)
    k = len(c) - 1  # hoy es la vela k+1: entrada si k está en la rejilla
    if k < LOOKBACK or (k - LOOKBACK) % HOLD:
        return None
    signal = c[k] / c[k - LOOKBACK] - 1
    rets = c[1:] / c[:-1] - 1
    sigma = float(np.std(rets[k - VOL_WINDOW:k], ddof=1))
    if signal == 0 or not sigma > 0:
        return {"direction": None, "sigma": sigma}
    return {"direction": "BUY" if signal > 0 else "SELL", "sigma": sigma}


def current_period_start(n_closed: int) -> Optional[int]:
    """Índice de la vela de entrada del periodo en curso cuando hoy NO es día de rebalanceo (o None)."""
    k = n_closed - 1
    if k < LOOKBACK:
        return None
    k_last = LOOKBACK + ((k - LOOKBACK) // HOLD) * HOLD
    return k_last + 1 if k_last + 1 <= k else None


def sessions_to_rebalance(n_closed: int) -> Optional[int]:
    """Sesiones que faltan para el próximo día de rebalanceo, contando HOY (la vela en curso) como 0.
    1 = mañana (la próxima sesión del broker, festivos incluidos porque se cuentan velas reales)."""
    start = current_period_start(n_closed)
    if start is None:
        return None
    return start + HOLD - n_closed


def next_weekday(day: date) -> date:
    from datetime import timedelta
    nxt = day + timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += timedelta(days=1)
    return nxt


def rebalance_reminder(status: dict, local_utc_offset_h: float) -> Optional[tuple[str, str]]:
    """(texto, fecha del servidor del aviso) si mañana hay rebalanceo de H-B en algún símbolo; si no, None.
    La ventana de H-B es de ENTRY_HOUR_SERVER a LAST_HOUR_SERVER (hora del servidor) del día de rebalanceo."""
    from datetime import timedelta
    due = {s: v for s, v in status.items() if v.get("sesiones_para_rebalanceo") == 1 and v.get("hoy_servidor")}
    if not due:
        return None
    any_v = next(iter(due.values()))
    today = date.fromisoformat(any_v["hoy_servidor"])
    day = next_weekday(today)
    shift = timedelta(hours=local_utc_offset_h - any_v.get("offset_servidor_h", 0))
    opens = datetime.combine(day, datetime.min.time()) + timedelta(hours=ENTRY_HOUR_SERVER) + shift
    closes = datetime.combine(day, datetime.min.time()) + timedelta(hours=LAST_HOUR_SERVER) + shift
    days = {0: "lunes", 1: "martes", 2: "miércoles", 3: "jueves", 4: "viernes", 5: "sábado", 6: "domingo"}
    fmt = lambda d: f"{days[d.weekday()]} {d.strftime('%d/%m %H:%M')}"
    text = (f"⏰ Mañana es día de rebalanceo de H-B en {', '.join(sorted(due))} (sesión del {day.strftime('%d/%m')}, o la siguiente si es festivo).\n"
            f"Deja el PC encendido un rato entre el {fmt(opens)} y el {fmt(closes)} (tu hora): H-B cierra el periodo "
            f"anterior y abre el nuevo. Si el PC está apagado toda esa ventana, pierde la operación de este mes "
            f"(nunca entra tarde).")
    return text, any_v["hoy_servidor"]


def tag_for(day: date) -> str:
    return f"{TAG} {day.isoformat()}"


def is_hb(position) -> bool:
    return str(getattr(position, "comment", "")).startswith(TAG)


def risk_px(price: float, sigma: float) -> float:
    return price * sigma * math.sqrt(HOLD)


def levels(direction: str, price: float, r_px: float) -> tuple[float, float]:
    """(stop de emergencia a CATASTROPHIC_R, referencia de 1R para medir el resultado en R)."""
    sign = -1 if direction == "BUY" else 1
    return price + sign * CATASTROPHIC_R * r_px, price + sign * r_px


# ---------------------------------------------------------------- ejecutor

@dataclass
class HBExecutor:
    mt5: object
    download_rates: Callable          # research.data.download_rates(mt5, symbol, "D1")
    resolve_symbol: Callable
    send_market_order: Callable
    close_position: Callable
    record_trade: Callable            # (symbol, direction, volume, result, sl_ref) -> None
    notify: Callable                  # (text, key=None) -> None
    magic: int
    symbols: tuple = ("XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "US100")
    clock: Callable = time.time
    done: dict = field(default_factory=dict)      # símbolo -> fecha del servidor ya procesada
    retry_at: dict = field(default_factory=dict)  # símbolo -> no reintentar antes de
    status: dict = field(default_factory=dict)    # símbolo -> último estado (para el panel y /estado)
    server_offset_h: int = 0

    def run(self, stage: str, account: dict, allow_real: bool, gates_ok: bool, autotrading: bool) -> dict:
        for sym in self.symbols:
            try:
                self._run_symbol(sym, stage, account, allow_real, gates_ok, autotrading)
            except Exception as e:  # noqa: BLE001 - un símbolo con problemas no frena a los demás ni al escáner
                self.status[sym] = {"estado": f"error: {e}"}
                print(f"[H-B] {sym}: {e}")
        return self.status

    def _server_day(self, broker: str) -> Optional[tuple[date, int]]:
        rates = self.mt5.copy_rates_from_pos(broker, self.mt5.TIMEFRAME_D1, 0, 1)
        tick = self.mt5.symbol_info_tick(broker)
        if rates is None or not len(rates) or not tick:
            return None
        today = datetime.fromtimestamp(int(rates[0]["time"]), timezone.utc).date()
        server_now = datetime.fromtimestamp(int(tick.time), timezone.utc)
        if server_now.date() != today:
            return None  # mercado sin la vela de hoy (fin de semana, festivo)
        # Desfase del servidor respecto a UTC (la hora del tick es la del servidor), redondeado a horas
        self.server_offset_h = round((int(tick.time) - self.clock()) / 3600)
        return today, server_now.hour

    def _run_symbol(self, sym: str, stage: str, account: dict, allow_real: bool, gates_ok: bool,
                    autotrading: bool) -> None:
        broker = self.resolve_symbol(sym)
        if not broker:
            return
        day = self._server_day(broker)
        if day is None:
            return
        today, hour = day
        if self.done.get(sym) == today or not (ENTRY_HOUR_SERVER <= hour < LAST_HOUR_SERVER):
            return
        if self.clock() < self.retry_at.get(sym, 0):
            return

        df = self.download_rates(self.mt5, sym, "D1").sort_values("time").reset_index(drop=True)
        last_closed = datetime.fromtimestamp(int(df["time"].iloc[-1]), timezone.utc).date()
        if last_closed >= today:
            return  # el historial aún no separa la vela de hoy
        positions = [p for p in (self.mt5.positions_get(symbol=broker) or []) if p.magic == self.magic and is_hb(p)]
        plan = rebalance_plan(df["close"].to_numpy(float))

        if plan is None:
            start = current_period_start(len(df))
            expected = tag_for(datetime.fromtimestamp(int(df["time"].iloc[start]), timezone.utc).date()) \
                if start is not None else None
            stale = [p for p in positions if not expected or not p.comment.startswith(expected)]
            for p in stale:  # periodo vencido sin cerrar (el motor estaba apagado el día de rebalanceo)
                self._close(sym, p, "periodo vencido")
            self.status[sym] = {"estado": "manteniendo" if positions and not stale else "sin posición",
                                "periodo": expected, "sesiones_para_rebalanceo": sessions_to_rebalance(len(df)),
                                "hoy_servidor": today.isoformat(), "offset_servidor_h": self.server_offset_h}
            self.done[sym] = today
            return

        tag = tag_for(today)
        for p in positions:
            if not p.comment.startswith(tag):
                self._close(sym, p, "fin del periodo de 21 sesiones")
        if any(p.comment.startswith(tag) for p in positions):
            self.status[sym] = {"estado": "abierta hoy", "periodo": tag}
            self.done[sym] = today
            return
        if plan["direction"] is None:
            self.status[sym] = {"estado": "sin señal en este rebalanceo", "periodo": tag}
            self.done[sym] = today
            return

        ok, why = estrategias.can_send(stage, account, allow_real)
        if not (ok and gates_ok and autotrading):
            reason = why if not ok else ("auto-trading apagado" if not autotrading else "pausa o cuenta no apta")
            self.status[sym] = {"estado": f"señal {plan['direction']} sin enviar: {reason}", "periodo": tag}
            if stage == estrategias.SOMBRA:
                self.done[sym] = today  # en sombra no hay nada que reintentar hoy
            else:
                self.retry_at[sym] = self.clock() + BLOCKED_RECHECK_SECONDS  # pausa o interruptor: se revisa luego
            return
        self._open(sym, broker, plan, stage, tag)

    def _open(self, sym: str, broker: str, plan: dict, stage: str, tag: str) -> None:
        direction = plan["direction"]
        tick = self.mt5.symbol_info_tick(broker)
        info = self.mt5.symbol_info(broker)
        acc = self.mt5.account_info()
        price = tick.ask if direction == "BUY" else tick.bid
        r_px = risk_px(price, plan["sigma"])
        sl, sl_ref = levels(direction, price, r_px)
        order_type = self.mt5.ORDER_TYPE_BUY if direction == "BUY" else self.mt5.ORDER_TYPE_SELL
        loss_one_lot = abs(self.mt5.order_calc_profit(order_type, broker, 1.0, price, sl_ref) or 0.0)
        base = acc.balance * BASE_RISK_PCT / 100 / loss_one_lot if loss_one_lot > 0 else 0.0
        volume = estrategias.scale_volume(base, stage, info.volume_min, info.volume_step)
        if volume is None:
            self.status[sym] = {"estado": "lote mínimo por encima del riesgo de la etapa: no se abre", "periodo": tag}
            self.done[sym] = datetime.fromtimestamp(int(tick.time), timezone.utc).date()
            return
        result, err, vol = self.send_market_order(broker, direction, volume, sl, 0.0, self.magic, tag,
                                                  require_tp=False)
        if result is None:
            self.retry_at[sym] = self.clock() + RETRY_SECONDS
            self.status[sym] = {"estado": f"orden rechazada, reintento en 10 min: {err}", "periodo": tag}
            self.notify(f"⛔ H-B {direction} {sym} rechazada: {err}", key=f"hb_rechazada_{sym}")
            return
        self.record_trade(sym, direction, vol, result, sl_ref)
        self.status[sym] = {"estado": f"abierta {direction} {vol} L", "periodo": tag}
        self.done[sym] = datetime.fromtimestamp(int(tick.time), timezone.utc).date()
        self.notify(f"📈 H-B {direction} {sym} {vol} L @ {result.price} · 1R = {r_px:.5g} · stop de emergencia "
                    f"{sl:.5g} (3R) · sale en 21 sesiones")

    def _close(self, sym: str, position, why: str) -> None:
        result, err = self.close_position(position, f"{TAG} cierre")
        if result is None:
            self.notify(f"⛔ H-B {sym}: no se pudo cerrar #{position.ticket} ({why}): {err}", key=f"hb_cierre_{sym}")
        else:
            self.notify(f"🏁 H-B {sym}: cerrada #{position.ticket} ({why}) @ {result.price}")
