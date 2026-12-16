import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import math
import os
import signal
import time
from typing import Optional
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
import pandas as pd
import numpy as np
import MetaTrader5 as mt5

from engine_auth import (
    LECTURA, OPERAR, bearer_from_header, bearer_from_subprotocols, keys_from_env, load_env_file,
)

# motor.env (no se sube a git) antes de leer cualquier variable: claves, MT5_PATH, QUANT_ALLOWED_ORIGINS
load_env_file()
KEYS = keys_from_env()

from signal_engine import QuantSignalEngine, resolve_symbol, EMA_WARMUP_BARS
from signal_context import TREND_LOOKBACK, annotate, plan_money, stale_execution_reason, trend_12m
from costs import extra_cost_px, load_costs
from execution import requested_price, send_plan_orders
from journal import journal_stats
import backtest
import forward
from risk_guardian import DailyKillSwitch
from news_filter import COLOMBIA_TZ, MarketEnvironmentFilter, desk_verdict
import view_relay
import bot_runtime
import alertas
import guardian
import cloud_sync
import estrategias
import hb_executor
from execution import close_position, send_market_order
from quant_bot_copilot import QuantBotCopilot
from database import (
    init_db, SessionLocal, TradeRecord, KillSwitchEvent,
    log_strong_signal_if_new, sync_open_trades_with_mt5_history, load_setting, save_setting,
    add_equity_sample, recent_equity, set_server_offset
)

WATCHLIST = ["XAUUSD", "EURUSD", "GBPUSD", "US100", "USDJPY"]
MAGIC_NUMBER = 202605
auto_trading_enabled = False  # se recupera de la base de datos al arrancar (lifespan)
AUTO_TRADE_RETRY_SECONDS = 120
# Cuenta REAL: el auto-trading no opera salvo que esta variable lo permita explícitamente (motor.env)
ALLOW_REAL = os.environ.get("MT5_ALLOW_REAL", "").strip().lower() in ("1", "true", "si", "sí", "yes")
ACCOUNT_CHECK_SECONDS = 60
account_state: dict = bot_runtime.account_check(None, None, mt5)
_account_checked_at = 0.0
_instance_lock = None
_common_files_dir = None  # <carpeta común de MT5>/Files: latido para el EA Guardián y su estado

# Fase 2: avisos y control por Telegram (alertas.py). Sin TELEGRAM_* en motor.env, los avisos solo van al log.
notifier = alertas.notifier_from_env()
# Fase 8: copia en la nube para el celular (Neon vía /api/sync). Sin sync_token.local, desactivada.
cloud = cloud_sync.from_env()
notifier.listener = cloud.record_event
bot_paused = False            # /pausar: no abre posiciones nuevas; distinto del interruptor de auto-trading
_command_poller = None
_last_signal_state: dict[str, str] = {}
_calendar_ok: Optional[bool] = None
PERIODIC_CHECK_SECONDS = 60
# Fase 4: etapa de cada estrategia (SOMBRA, ENSAYO_DEMO, REAL_MICRO, REAL), guardada en bot_settings["etapas"]
strategy_stages: dict = estrategias.normalize(None)
_strategy_live: dict = {}   # estrategia -> estadísticas en vivo desde que entró en su etapa (se recalcula cada minuto)
RULES_CHECK_SECONDS = 6 * 3600
_last_periodic_check = 0.0
guardian_watch = bot_runtime.DownWatcher(grace=600, repeat=6 * 3600)
_server_offset_h = 2
EQUITY_SAMPLE_SECONDS = 300
EQUITY_SENT_HOURS = 36   # se reenvían las últimas 36 h en cada sincronización: el «upsert» las ignora si ya están
_last_equity_sample = 0.0
_last_rules_check = 0.0
backtest_results = backtest.load_results()
backtest_running = False
auto_trade_cooldown: dict[str, float] = {}
latest_market: dict = {}
view_publisher = view_relay.from_env()

engine = QuantSignalEngine(risk_percent=1.0)
kill_switch = DailyKillSwitch(max_daily_loss_pct=3.0, magic=MAGIC_NUMBER)
env_filter = MarketEnvironmentFilter(
    cache_path=os.path.join(os.path.dirname(os.path.abspath(__file__)), "news_cache.json")
)
bot_copilot = QuantBotCopilot()
COSTS = load_costs()  # costes.json se lee una vez, no en cada escaneo

# Tendencia de 12 meses (D1) por símbolo: cambia una vez al día, no hace falta pedirla cada 1,5 s
TREND_REFRESH_SECONDS = 1800
_trend_cache: dict[str, tuple[float, Optional[dict]]] = {}


def trend_for(broker_symbol: str) -> Optional[dict]:
    cached = _trend_cache.get(broker_symbol)
    if cached and time.time() - cached[0] < TREND_REFRESH_SECONDS:
        return cached[1]
    trend = None
    try:
        # Desde 1: solo velas D1 cerradas, igual que el historial de H-B
        rates = mt5.copy_rates_from_pos(broker_symbol, mt5.TIMEFRAME_D1, 1, TREND_LOOKBACK + 5)
        if rates is not None and len(rates):
            trend = trend_12m(rates["close"])
    except Exception as e:
        print(f"[Trend] {broker_symbol}: {e}")
    _trend_cache[broker_symbol] = (time.time(), trend)
    return trend


def add_signal_context(res: dict, symbol: str) -> dict:
    """Tendencia 12 m, coste en R, dinero en riesgo y lista de verificación (solo lectura: no cambia la señal)."""
    if res.get("direction") not in ("BUY", "SELL"):
        return res
    broker = res["broker_symbol"]
    tick = mt5.symbol_info_tick(broker)
    spread = max(0.0, tick.ask - tick.bid) if tick else 0.0
    annotate(res, trend_for(broker), spread, extra_cost_px(symbol, price=res.get("entry_price"), costs=COSTS))
    res["money"] = plan_money(mt5, broker, res["direction"], res.get("recommended_lot", 0.0),
                              res.get("entry_price", 0.0), res.get("sl", 0.0), res.get("tp1"), res.get("tp"))
    return res

def set_autotrading(enabled: bool, reason: str = "") -> None:
    """Cambia el auto-trading y lo guarda: tras un reinicio el motor vuelve al mismo estado."""
    global auto_trading_enabled
    auto_trading_enabled = bool(enabled)
    save_setting("autotrading", auto_trading_enabled)
    if reason:
        bot_copilot.log_event(reason, "SYSTEM")


def refresh_account_state(force: bool = False) -> dict:
    """Relee el tipo de cuenta y el botón Algo Trading cada minuto; avisa en la bitácora cuando cambia."""
    global account_state, _account_checked_at, _common_files_dir
    now = time.time()
    if not force and now - _account_checked_at < ACCOUNT_CHECK_SECONDS:
        return account_state
    _account_checked_at = now
    try:
        terminal = mt5.terminal_info()
        new_state = bot_runtime.account_check(mt5.account_info(), terminal, mt5)
        _common_files_dir = guardian.common_files_dir(terminal) or _common_files_dir
    except Exception as e:
        print(f"[Cuenta] No se pudo leer: {e}")
        return account_state
    new_state["guardian"] = guardian.read_status(_common_files_dir, now)
    update_server_offset(now)
    # Aviso por Telegram si el EA Guardián lleva más de 10 min caído (antes solo quedaba en el panel y en /estado)
    verdict = guardian_watch.update(bool(new_state["guardian"]["alive"]), now)
    if verdict == "caido":
        notifier.notify(f"🛡️ El EA Guardián lleva {guardian_watch.minutes_down(now):.0f} min sin funcionar. El bot sigue "
                        "operando y el motor mueve el breakeven como respaldo, pero falta el kill switch independiente. "
                        "En MetaTrader, arrastra GuardianSenales a un gráfico (guía de uso).")
    elif verdict == "recuperado":
        notifier.notify("🛡️ El EA Guardián vuelve a estar activo.")
    if not new_state["guardian"]["alive"]:
        new_state["warnings"].append(
            "El EA Guardián no está activo en MetaTrader: el breakeven de la pata TP2 depende de que el motor siga en marcha."
        )
    elif new_state["guardian"]["locked"]:
        new_state["warnings"].append("El kill switch del EA Guardián está activo: cierra cualquier posición nueva del bot hoy.")
    if new_state["warnings"] != account_state.get("warnings") or new_state["login"] != account_state.get("login"):
        for w in new_state["warnings"]:
            bot_copilot.log_event(f"⚠️ {w}", "CRITICAL")
    account_state = new_state
    return account_state


def update_server_offset(now: float) -> None:
    """Mantiene al día el desfase del servidor (para convertir las horas de MT5 a UTC): usa ticks frescos de los
    símbolos vigilados, nunca cambia con el mercado cerrado y se guarda para el siguiente arranque."""
    global _server_offset_h
    try:
        ticks = []
        for sym in WATCHLIST:
            broker = resolve_symbol(sym)
            tick = mt5.symbol_info_tick(broker) if broker else None
            if tick:
                ticks.append(tick.time)
        new = bot_runtime.estimate_server_offset_hours(ticks, now, previous=_server_offset_h)
    except Exception as e:
        print(f"[Hora] No se pudo estimar el desfase del servidor: {e}")
        return
    if new is not None and new != _server_offset_h:
        _server_offset_h = new
        save_setting("server_offset_h", new)
        bot_copilot.log_event(f"🕒 Desfase del servidor del broker: UTC{new:+d}", "SYSTEM")
    set_server_offset(_server_offset_h)


def set_paused(paused: bool, source: str) -> str:
    """Pausa del bot (Telegram). Las posiciones abiertas se siguen gestionando; solo se dejan de abrir nuevas."""
    global bot_paused
    bot_paused = bool(paused)
    save_setting("paused", bot_paused)
    msg = (f"⏸️ Bot EN PAUSA ({source}): no abre posiciones nuevas; las abiertas se siguen gestionando."
           if bot_paused else f"▶️ Pausa retirada ({source}).")
    if not bot_paused and not auto_trading_enabled:
        msg += " El auto-trading sigue APAGADO: enciéndelo desde el panel local si quieres que opere."
    bot_copilot.log_event(msg, "SYSTEM")
    return msg


def closed_r_since(hours: float) -> dict:
    """Planes cerrados en las últimas `hours` horas y su R sumado (las dos patas de un plan cuentan como uno)."""
    try:
        with SessionLocal() as db:
            rows = db.query(TradeRecord).filter(
                TradeRecord.status == "CLOSED",
                TradeRecord.close_time >= datetime.now() - timedelta(hours=hours),
            ).all()
        return {"n": len({r.group_id or r.ticket for r in rows}), "r": round(sum(r.r_multiple or 0.0 for r in rows), 2)}
    except Exception as e:
        print(f"[Resumen] No se pudo leer la bitácora: {e}")
        return {"n": 0, "r": 0.0}


def is_motor_auto_operating(autotrading: bool, paused: bool, risk_locked: bool, stage: str,
                            account: dict, allow_real: bool) -> bool:
    """¿Está el motor intradía operando solo ahora mismo?
    Cuando opera solo, Telegram recibe únicamente las órdenes reales ejecutadas (entradas/salidas/emergencias),
    no avisos previos de señal por avisar."""
    return (
        bool(autotrading)
        and not paused
        and not risk_locked
        and estrategias.can_send(stage, account, allow_real)[0]
        and auto_trade_account_ok(account, allow_real)
    )


def signal_is_actionable(sig: dict) -> bool:
    """Señal puntual y realmente operable: gatillo confirmado, en horario, sin noticia, con riesgo y score válidos."""
    if sig.get("state") != "ACTIVADA" or sig.get("direction") not in ("BUY", "SELL"):
        return False
    if sig.get("lot_exceeds_risk", False) or not sig.get("bot_approved", True):
        return False
    env = sig.get("environment")
    return True if env is None else bool(env.get("allowed"))


def signal_alerts(signals: list[dict], last_state: dict, *, auto_operating: bool = False) -> list[tuple[str, str]]:
    """Avisos puntuales de señal ACTIVADA SOLO cuando el bot NO está operando solo.

    - Si `auto_operating=True`, el motor ya ejecuta por su cuenta y avisa al abrir la orden real (`open_plan`): no se
      duplica ni se llena Telegram de señales informativas.
    - Si `auto_operating=False` (modo manual), solo avisa señales realmente operables (en horario, sin noticias ni
      bloqueos) y como máximo una vez por vela M15 de origen.
    """
    out = []
    for sig in signals:
        sym, state = sig.get("symbol"), sig.get("state")
        if not sym:
            continue
        prev_state = last_state.get(sym)
        origin = sig.get("origin_bar_close")
        bar_key = f"{sym}:bar"
        bar_id = (sig.get("direction"), origin) if origin is not None else None
        fresh_activation = (last_state.get(bar_key) != bar_id) if bar_id is not None else (prev_state != "ACTIVADA")
        if not auto_operating and signal_is_actionable(sig) and fresh_activation:
            edge = "con ventaja validada: el auto-trading puede operarla" if sig.get("auto_eligible") else \
                "SIN ventaja demostrada: solo lectura"
            out.append((
                f"⚡ {sym} {sig.get('direction')} ACTIVADA @ {sig.get('entry_price')} · SL {sig.get('sl')} · "
                f"TP1 {sig.get('tp1')} · TP2 {sig.get('tp')}\n{edge}",
                f"senal_{sym}_{sig.get('direction')}",
            ))
            if bar_id is not None:
                last_state[bar_key] = bar_id
        last_state[sym] = state or ""
    return out


def periodic_checks(now: float) -> None:
    """Cada minuto, desde el escáner: calendario de noticias, reglas congeladas y resumen diario."""
    global _calendar_ok, _last_rules_check
    check_degradation()
    sample_equity(now)
    ok, msg = env_filter.calendar_status()
    now_col = datetime.now(COLOMBIA_TZ)
    in_session = env_filter.session_start_hour <= now_col.hour < env_filter.session_end_hour and now_col.weekday() < 5
    # Sin avisos por avisar: solo alertar si el calendario caduca en pleno horario operativo (nunca «recuperado» ni de noche)
    if _calendar_ok is not None and not ok and _calendar_ok and in_session:
        notifier.notify(f"🗞️ Sin calendario de noticias reciente en horario operativo: entradas bloqueadas. {msg}",
                        key="calendario")
    _calendar_ok = ok

    if now - _last_rules_check >= RULES_CHECK_SECONDS:
        _last_rules_check = now
        cfg = forward.load_config()
        changed = forward.changed_rules(cfg) if cfg else []
        if changed:
            notifier.notify("🧊 Reglas congeladas modificadas: " + ", ".join(changed) +
                            ". La prueba a futuro deja de valer desde ahora.", key="reglas")

    now_local = datetime.now()
    today = now_local.strftime("%Y-%m-%d")
    if load_setting("backup_on") != today:
        try:
            copy = bot_runtime.backup_database(bot_runtime.ROOT / "quant_terminal.db", day=today)
            save_setting("backup_on", today)
            if copy:
                print(f"[Copia] {copy.name}")
        except Exception as e:
            notifier.notify(f"⚠️ No se pudo hacer la copia diaria de la base de datos: {e}", key="copia_db")
    run_weekly_forward(now_local)
    reminder = hb_executor.rebalance_reminder(
        hb_runner.status, datetime.now().astimezone().utcoffset().total_seconds() / 3600)
    if reminder and load_setting("hb_aviso_rebalanceo") != reminder[1]:
        notifier.notify(reminder[0])
        save_setting("hb_aviso_rebalanceo", reminder[1])
    if alertas.summary_due(now_local, load_setting("summary_sent_on"), alertas.summary_hour()):
        text = alertas.build_daily_summary(now_local, latest_market, bot_paused, auto_trading_enabled,
                                           closed_r_since(24), closed_r_since(24 * 7), forward.load_results())
        notifier.notify(text)
        save_setting("summary_sent_on", now_local.strftime("%Y-%m-%d"))


def run_weekly_forward(now_local: datetime) -> None:
    """Fase 5: en fin de semana recalcula la prueba a futuro y la manda por Telegram (antes era manual)."""
    global backtest_running
    if backtest_running or not is_mt5_live():
        return
    if not alertas.weekly_forward_due(now_local, (forward.load_results() or {}).get("generado")):
        return
    if forward.load_config() is None:
        return
    backtest_running = True
    bot_runtime.write_heartbeat(grace_seconds=bot_runtime.LONG_TASK_GRACE_SECONDS, mt5_connected=True)
    try:
        results = forward.run(mt5)
        bot_copilot.log_event("🧪 Prueba a futuro semanal actualizada", "SYSTEM")
        notifier.notify(alertas.build_forward_report(results))
        for key, text in alertas.decision_alerts(results):
            if not load_setting(f"aviso_{key}"):
                notifier.notify(text)
                save_setting(f"aviso_{key}", results.get("generado") or True)
    except Exception as e:
        notifier.notify(f"⚠️ No se pudo calcular la prueba a futuro semanal: {e}", key="forward_semanal")
    finally:
        backtest_running = False


def sample_equity(now: float) -> bool:
    """Guarda balance y equidad cada 5 min (solo con MT5 conectado y datos reales de la cuenta)."""
    global _last_equity_sample
    if now - _last_equity_sample < EQUITY_SAMPLE_SECONDS:
        return False
    acc = latest_market.get("account") or {}
    if not latest_market.get("mt5_connected") or not acc.get("equity") or not acc.get("balance"):
        return False
    _last_equity_sample = now
    return add_equity_sample(acc["balance"], acc["equity"])


def build_cloud_payload() -> dict:
    """Se ejecuta en el hilo de la nube: lee la última foto (nunca llama a MT5) y la bitácora."""
    with SessionLocal() as db:
        rows = db.query(TradeRecord).order_by(TradeRecord.id.desc()).limit(cloud_sync.TRADES_SENT).all()
        trades = [cloud_sync.trade_payload(t) for t in rows]
    return {"status": cloud_sync.status_payload(latest_market, latest_market.get("strategies") or {}),
            "trades": trades, "forward": forward.load_results(), "equity": recent_equity(EQUITY_SENT_HOURS)}


def cloud_tick(now: float) -> None:
    """Desde el escáner: envía el historial si toca, o mira si la web pidió pausar/reanudar."""
    if cloud.sync_due(now):
        cloud.run_in_background(cloud.send, build_cloud_payload)
    elif cloud.poll_due(now):
        cloud.run_in_background(cloud.poll_command, lambda action: set_paused(action == "pausar", "web"))


def start_command_poller() -> None:
    """Comandos de Telegram en un hilo propio. Solo leen la última foto (nunca llaman a MT5 desde otro hilo)."""
    global _command_poller
    token, chat_id = alertas.settings_from_env()
    if not (token and chat_id):
        return
    _command_poller = alertas.CommandPoller(alertas.TelegramClient(token), chat_id, {
        "estado": lambda: alertas.format_status(latest_market, bot_paused, auto_trading_enabled),
        "posiciones": lambda: alertas.format_positions(latest_market),
        "pausar": lambda: set_paused(True, "Telegram"),
        "reanudar": lambda: set_paused(False, "Telegram"),
    })
    _command_poller.start()


def stage_of(strategy: str) -> str:
    return strategy_stages.get(strategy, {}).get("stage", estrategias.SOMBRA)


def live_r_since(strategy: str, since_iso: Optional[str]) -> list[float]:
    """R de cada plan cerrado de la estrategia desde `since_iso` (promedio ponderado de sus patas)."""
    try:
        with SessionLocal() as db:
            q = db.query(TradeRecord).filter(TradeRecord.status == "CLOSED", TradeRecord.r_multiple.isnot(None))
            if strategy == estrategias.MOTOR:
                q = q.filter((TradeRecord.strategy == strategy) | (TradeRecord.strategy.is_(None)))
            else:
                q = q.filter(TradeRecord.strategy == strategy)
            if since_iso:
                since = datetime.fromisoformat(since_iso).astimezone().replace(tzinfo=None)
                q = q.filter(TradeRecord.close_time >= since)
            # La R de cada pata es sobre SU propio riesgo (la mitad del plan): la del plan es el promedio ponderado
            # por volumen, igual que journal.plans(). Sumarlas duplicaba la R de los planes de dos patas.
            plans: dict = {}
            for t in q.all():
                key = t.group_id or t.ticket
                num, den = plans.get(key, (0.0, 0.0))
                vol = t.volume_initial or 0.0
                plans[key] = (num + (t.r_multiple or 0.0) * vol, den + vol)
        return [num / den if den else num for num, den in plans.values()]
    except Exception as e:
        print(f"[Etapas] No se pudo leer la bitácora de {strategy}: {e}")
        return []


def expected_r(strategy: str) -> float:
    cfg = forward.load_config() or {}
    return float((cfg.get("esperado_r") or {}).get(strategy, 0.0))


def evidence_ok(strategy: str) -> bool:
    if strategy == estrategias.HB:
        return estrategias.hb_evidence_ok(forward.load_results())
    # Motor: alguna pareja pasa la puerta del backtest (y al operar en real se exige además en ese par)
    return any(history_allows_auto(history_for(sym, 100)) for sym in WATCHLIST)


def set_stage(strategy: str, target: str, reason: str) -> dict:
    strategy_stages[strategy] = {"stage": target, "since": estrategias.now_iso(), "reason": reason}
    save_setting("etapas", strategy_stages)
    hb_runner.done.clear()  # el ejecutor de H-B reevalúa hoy con la etapa nueva
    msg = f"🎚️ {estrategias.NAMES[strategy]}: etapa {target} ({reason})"
    bot_copilot.log_event(msg, "SYSTEM")
    notifier.notify(msg)
    return strategy_stages[strategy]


def request_stage(strategy: str, target: str) -> tuple[bool, str]:
    """Cambio pedido por el dueño desde el panel local: subir exige las condiciones de estrategias.check_transition."""
    if strategy not in estrategias.STRATEGIES:
        return False, f"Estrategia desconocida: {strategy}"
    current = strategy_stages[strategy]
    ok, why = estrategias.check_transition(
        current["stage"], target, demo=bool(account_state.get("demo")), allow_real=ALLOW_REAL,
        evidence_ok=evidence_ok(strategy), live_rs=live_r_since(strategy, current.get("since")),
        expected_r=expected_r(strategy),
    )
    if ok:
        set_stage(strategy, target, why if "dueño" in why else f"{why} · decisión del dueño")
    return ok, why


def check_degradation() -> None:
    """Bajar es automático: si en vivo rinde claramente peor que lo esperado, vuelve a SOMBRA."""
    for s in estrategias.STRATEGIES:
        st = strategy_stages[s]
        rs = live_r_since(s, st.get("since"))
        _strategy_live[s] = estrategias.live_stats(rs)
        if st["stage"] != estrategias.SOMBRA and estrategias.degraded(rs, expected_r(s)):
            set_stage(s, estrategias.SOMBRA, f"degradación: {_strategy_live[s]['avg_r']:+.2f}R en "
                                              f"{len(rs)} planes, esperado {expected_r(s):+.2f}R")


def strategies_snapshot() -> dict:
    out = {}
    for s in estrategias.STRATEGIES:
        st = strategy_stages[s]
        send_ok, send_why = estrategias.can_send(st["stage"], account_state, ALLOW_REAL)
        out[s] = {**st, "name": estrategias.NAMES[s], "can_send": send_ok, "send_reason": send_why,
                  "live": _strategy_live.get(s, {"n": 0, "avg_r": None}), "expected_r": expected_r(s)}
    out[estrategias.HB]["symbols"] = dict(hb_runner.status)
    return out


def record_hb_trade(symbol: str, direction: str, volume: float, result, sl_ref: float) -> None:
    with SessionLocal() as db:
        db.add(TradeRecord(ticket=result.order, symbol=symbol, direction=direction, volume_initial=volume,
                           entry_price=result.price, requested_price=requested_price(result), sl_initial=sl_ref,
                           tp_initial=None, tp1=None, signal_score=None, group_id=None, leg="HB",
                           strategy=estrategias.HB, status="OPEN"))
        db.commit()


def _download_d1(mt5_module, symbol: str, tf: str):
    from research import data
    return data.download_rates(mt5_module, symbol, tf)


hb_runner = hb_executor.HBExecutor(
    mt5=mt5, download_rates=_download_d1, resolve_symbol=resolve_symbol, send_market_order=send_market_order,
    close_position=close_position, record_trade=record_hb_trade,
    notify=lambda text, key=None: notifier.notify(text, key=key), magic=MAGIC_NUMBER,
)


def is_hb_position(p) -> bool:
    return hb_executor.is_hb(p)


def auto_trade_account_ok(state: dict, allow_real: bool) -> bool:
    """La cuenta permite operar solo: datos conocidos, Algo Trading encendido y demo (o real autorizada)."""
    return bool(state.get("known") and state.get("algo_trading") and (state.get("demo") or allow_real))


def auto_trade_gates_ok(state: dict, allow_real: bool, paused: bool) -> bool:
    """Puertas del bot que no dependen de la señal: cuenta apta y sin pausa (/pausar de Telegram)."""
    return auto_trade_account_ok(state, allow_real) and not paused


# In-memory Demo/Simulation state for when MT5 is offline
simulated_account = {
    "balance": 100000.0,
    "equity": 100000.0,
    "profit": 0.0,
    "margin": 0.0,
    "free_margin": 100000.0,
}
simulated_positions: list[dict] = []
next_virtual_ticket = 910401

BASE_PRICES = {
    "XAUUSD": 2654.50,
    "EURUSD": 1.08720,
    "GBPUSD": 1.29850,
    "US100": 20240.00,
    "USDJPY": 152.650,
}

VOLATILITY = {
    "XAUUSD": 0.85,
    "EURUSD": 0.00018,
    "GBPUSD": 0.00022,
    "US100": 8.50,
    "USDJPY": 0.055,
}

DECIMALS = {
    "XAUUSD": 2,
    "EURUSD": 5,
    "GBPUSD": 5,
    "US100": 2,
    "USDJPY": 3,
}

TF_SECONDS = {
    "M1": 60,
    "M5": 300,
    "M15": 900,
    "H1": 3600,
    "H4": 14400,
    "D1": 86400,
}

CONTRACT_MULTIPLIERS = {
    "XAUUSD": 100.0,
    "EURUSD": 100000.0,
    "GBPUSD": 100000.0,
    "US100": 20.0,
    "USDJPY": 1000.0,
}

MT5_PATH = os.environ.get("MT5_PATH", r"C:\Program Files\MetaTrader 5\terminal64.exe")

mt5_status_message = ""

def describe_mt5_error(err) -> str:
    code = err[0] if err else 0
    if not os.path.exists(MT5_PATH):
        return f"MetaTrader 5 no está instalado en {MT5_PATH}"
    if code == -6:
        return "MT5 está abierto pero sin sesión: inicia sesión en tu cuenta (Archivo → Conectarse a una cuenta de trading)"
    if code == -10003:
        return "No se pudo abrir la terminal MetaTrader 5"
    if code == -10005:
        return "MT5 tardó demasiado en responder; se reintentará"
    return f"MT5 no disponible ({err})"

def mt5_initialize() -> bool:
    """Conecta con la terminal indicando la ruta: sin ella la librería no la encuentra (error -10003)."""
    global mt5_status_message
    try:
        ok = bool(mt5.initialize(path=MT5_PATH)) if os.path.exists(MT5_PATH) else bool(mt5.initialize())
        mt5_status_message = "" if ok else describe_mt5_error(mt5.last_error())
        return ok
    except Exception as e:
        mt5_status_message = f"Error al conectar con MT5: {e}"
        return False

def offline_signal(symbol: str) -> dict:
    """Placeholder no operable: sin precios reales de MT5 no se emiten BUY/SELL."""
    return {
        "symbol": symbol,
        "direction": "NEUTRAL",
        "score": 0,
        "quality": "WAIT",
        "entry_price": 0.0,
        "sl": 0.0,
        "tp": 0.0,
        "recommended_lot": 0.0,
        "rr_ratio": 0.0,
        "atr": 0.0,
        "spread_points": 0,
        "reasons": ["⛔ MT5 desconectado: sin precios reales no hay señal. Abre MetaTrader 5 e inicia sesión."],
        "bot_approved": False,
        "data_source": "OFFLINE",
    }

def is_mt5_live() -> bool:
    try:
        term = mt5.terminal_info()
        return bool(term and term.connected)
    except Exception:
        return False

def get_simulated_dataframe(symbol: str, tf_str: str = "M15", bars: int = 300) -> pd.DataFrame:
    interval = TF_SECONDS.get(tf_str.upper(), 900)
    now_ts = int(time.time())
    current_bar_ts = (now_ts // interval) * interval

    base_price = BASE_PRICES.get(symbol, 100.0)
    vol = VOLATILITY.get(symbol, 0.5)
    decimals = DECIMALS.get(symbol, 2)

    # Deterministic seed per symbol and bar offset to maintain continuous smooth chart
    np.random.seed(abs(hash(symbol)) % 100000)
    steps = np.random.normal(0, vol, bars)
    trend = np.linspace(-vol * 4, vol * 6, bars)
    closes = base_price + np.cumsum(steps) + trend

    data = []
    start_ts = current_bar_ts - (bars - 1) * interval
    for i in range(bars):
        c_bar_ts = start_ts + i * interval
        close_p = round(float(closes[i]), decimals)
        prev_c = round(float(closes[i-1]), decimals) if i > 0 else close_p
        open_p = prev_c
        w_vol = abs(float(np.random.uniform(0.1, 1.2) * vol))
        high_p = round(max(open_p, close_p) + w_vol, decimals)
        low_p = round(min(open_p, close_p) - w_vol, decimals)
        vol_val = int(np.random.randint(120, 850))
        data.append({
            "time": c_bar_ts,
            "open": open_p,
            "high": high_p,
            "low": low_p,
            "close": close_p,
            "tick_volume": vol_val
        })
    df = pd.DataFrame(data)
    df["ema21"] = df["close"].ewm(span=21, adjust=False).mean()
    df["ema50"] = df["close"].ewm(span=50, adjust=False).mean()
    df["ema200"] = df["close"].ewm(span=200, adjust=False).mean()
    return df

def get_simulated_tick(symbol: str) -> tuple[float, float]:
    df = get_simulated_dataframe(symbol, "M15", 10)
    last = df.iloc[-1]
    vol = VOLATILITY.get(symbol, 0.5)
    decimals = DECIMALS.get(symbol, 2)
    spread = vol * 0.25
    bid = round(float(last["close"]), decimals)
    ask = round(bid + spread, decimals)
    return bid, ask

class ActiveClients:
    def __init__(self):
        self.connections: list[WebSocket] = []

    async def broadcast(self, payload: dict):
        for conn in list(self.connections):
            try:
                await conn.send_json(payload)
            except Exception:
                if conn in self.connections:
                    self.connections.remove(conn)

clients = ActiveClients()

def get_filling_mode(symbol: str) -> int:
    try:
        sym_info = mt5.symbol_info(symbol)
        if not sym_info:
            return mt5.ORDER_FILLING_IOC
        if sym_info.filling_mode & 2:
            return mt5.ORDER_FILLING_IOC
        elif sym_info.filling_mode & 1:
            return mt5.ORDER_FILLING_FOK
        return mt5.ORDER_FILLING_RETURN
    except Exception:
        return 1

TIMEFRAME_MAP = {
    "M1": mt5.TIMEFRAME_M1,
    "M5": mt5.TIMEFRAME_M5,
    "M15": mt5.TIMEFRAME_M15,
    "H1": mt5.TIMEFRAME_H1,
    "H4": mt5.TIMEFRAME_H4,
    "D1": mt5.TIMEFRAME_D1,
}

def build_chart_dataframe(symbol: str, tf_str: str = "M15", bars: int = 300) -> pd.DataFrame:
    if is_mt5_live():
        tf = TIMEFRAME_MAP.get(tf_str.upper(), mt5.TIMEFRAME_M15)
        try:
            broker_symbol = resolve_symbol(symbol)
            rates = mt5.copy_rates_from_pos(broker_symbol, tf, 0, bars + EMA_WARMUP_BARS) if broker_symbol else None
            if rates is not None and len(rates) > 0:
                df = pd.DataFrame(rates)
                df["ema21"] = df["close"].ewm(span=21, adjust=False).mean()
                df["ema50"] = df["close"].ewm(span=50, adjust=False).mean()
                df["ema200"] = df["close"].ewm(span=200, adjust=False).mean()
                return df.tail(bars).reset_index(drop=True)
        except Exception as e:
            print(f"[Chart Error] {symbol}: {e}")

    # Seamless Simulation/Demo Fallback
    return get_simulated_dataframe(symbol, tf_str, bars)

def cap_volume(requested: float, max_lot: float, min_lot_exceeds_risk: bool, risk_pct: float) -> tuple[Optional[float], Optional[str]]:
    """Nunca aumenta el volumen: lo recorta al lote que arriesga como máximo risk_pct, o rechaza (None, motivo)."""
    if requested <= 0:
        return None, "El volumen debe ser mayor que 0"
    if min_lot_exceeds_risk:
        return None, f"Hasta el lote mínimo arriesga más del {risk_pct}% de la cuenta con este stop"
    if requested > max_lot + 1e-9:
        return max_lot, f"Volumen reducido de {requested} a {max_lot} L para no arriesgar más del {risk_pct}%"
    return requested, None


def risk_capped_volume(symbol: str, broker_symbol: str, direction: str, requested: float, sl: float):
    """Recalcula en el servidor, con el precio actual, el lote máximo para el stop pedido."""
    tick = mt5.symbol_info_tick(broker_symbol)
    if not tick or tick.bid <= 0:
        return None, "Sin cotización para calcular el riesgo"
    price = tick.ask if direction.upper() == "BUY" else tick.bid
    spread = max(0.0, tick.ask - tick.bid)
    # El SL se activa con el precio contrario: la pérdida real incluye el spread (igual que la señal)
    max_lot, exceeds = engine.calculate_lot_size(symbol, abs(price - sl) + spread, price=tick.ask)
    return cap_volume(requested, max_lot, exceeds, engine.risk_percent)


def open_plan(db, symbol: str, broker_symbol: str, direction: str, volume: float, sl: float,
              tp1: Optional[float], tp2: float, score: Optional[int], comment: str):
    """Envía el plan (dos patas TP1/TP2 si se puede) y registra cada pata en la bitácora. Devuelve (patas, error).

    En una cuenta netting las dos patas se fusionarían en una posición: ahí va una sola orden a TP2 y la app hace
    el parcial en TP1 (por eso la bitácora guarda tp1 en la pata UNICA).
    """
    split_ok = account_state.get("hedging") is not False
    legs, err = send_plan_orders(broker_symbol, direction, volume, sl, tp1 if split_ok else None, tp2,
                                 MAGIC_NUMBER, comment)
    group = legs[0][0].order if len(legs) > 1 or (legs and legs[0][2] == "TP1") else None
    for result, vol, leg in legs:
        db.add(TradeRecord(
            ticket=result.order,
            symbol=symbol,
            direction=direction.upper(),
            volume_initial=vol,
            entry_price=result.price,
            requested_price=requested_price(result),
            sl_initial=sl,
            tp_initial=tp1 if leg == "TP1" else tp2,
            # Solo la orden única necesita que la app haga el parcial en TP1; las patas lo tienen en el broker
            tp1=tp1 if leg == "UNICA" else None,
            signal_score=score,
            group_id=group,
            leg=leg,
            strategy=estrategias.MOTOR,
            status="OPEN",
        ))
    if legs:
        db.commit()
        slips = []
        for result, vol, leg in legs:
            req = requested_price(result)
            if req:
                slips.append(f"{leg} {vol} L @ {result.price} (pedido {req}, desliz. {result.price - req:+.5g})")
            else:
                slips.append(f"{leg} {vol} L @ {result.price}")
        notifier.notify(f"🚀 Orden {direction.upper()} {symbol} ({comment}): " + " · ".join(slips)
                        + (f"\n⚠️ {err}" if err else ""))
    else:
        notifier.notify(f"⛔ Orden {direction.upper()} {symbol} rechazada: {err}", key=f"orden_rechazada_{symbol}")
    return legs, err


async def market_scanner_loop():
    global auto_trading_enabled, next_virtual_ticket, latest_market, _last_periodic_check
    last_mt5_reconnect_check = 0.0

    while True:
        live_flag = None
        try:
            now_ts = time.time()
            # Periodic MT5 auto-connect attempt if offline
            if not is_mt5_live() and (now_ts - last_mt5_reconnect_check) > 5.0:
                last_mt5_reconnect_check = now_ts
                try:
                    if mt5_initialize():
                        if is_mt5_live():
                            bot_copilot.log_event("🟢 Terminal MetaTrader 5 conectado con éxito. Modo LIVE Broker activado.", "SYSTEM")
                except Exception:
                    pass

            live_mode = is_mt5_live()
            live_flag = live_mode
            if live_mode:
                refresh_account_state()
            was_locked = kill_switch.state.get("locked", False)

            if live_mode:
                risk_status = kill_switch.check_account_safety()
            else:
                sim_profit = sum(p["profit"] for p in simulated_positions)
                sim_equity = simulated_account["balance"] + sim_profit
                sim_pnl_pct = (sim_profit / simulated_account["balance"]) * 100.0 if simulated_account["balance"] > 0 else 0.0
                if not kill_switch.state.get("locked", False) and sim_pnl_pct <= -abs(kill_switch.max_daily_loss_pct):
                    kill_switch.state["locked"] = True
                    kill_switch.state["lock_reason"] = (
                        f"🚨 KILL SWITCH ACTIVADO (Demo): Pérdida {sim_pnl_pct:.2f}% superó el límite ({kill_switch.max_daily_loss_pct}%)."
                    )
                    simulated_positions.clear()
                risk_status = {
                    "locked": kill_switch.state.get("locked", False),
                    "starting_balance": round(simulated_account["balance"], 2),
                    "current_equity": round(sim_equity, 2),
                    "current_balance": round(simulated_account["balance"], 2),
                    "daily_pnl": round(sim_profit, 2),
                    "daily_pnl_pct": round(sim_pnl_pct, 2),
                    "lock_reason": kill_switch.state.get("lock_reason", ""),
                    "max_daily_loss_pct": kill_switch.max_daily_loss_pct
                }

            with SessionLocal() as db:
                if not was_locked and risk_status["locked"]:
                    db.add(KillSwitchEvent(
                        starting_balance=risk_status["starting_balance"],
                        trigger_equity=risk_status["current_equity"],
                        daily_loss_pct=risk_status["daily_pnl_pct"],
                        reason=risk_status["lock_reason"]
                    ))
                    db.commit()
                    set_autotrading(False)
                    bot_copilot.log_event("🚨 Kill Switch Bloqueó el Trading Automático.", "CRITICAL")
                    notifier.notify(f"🚨 KILL SWITCH: pérdida del día {risk_status['daily_pnl_pct']:.2f}%. "
                                    "Entradas bloqueadas y auto-trading apagado.", key="kill_switch")

                if live_mode:
                    sync_open_trades_with_mt5_history(db)
                    if not risk_status["locked"]:
                        trade_meta = {
                            t.ticket: {
                                "risk": abs(t.entry_price - t.sl_initial) if t.entry_price and t.sl_initial else None,
                                "tp1": t.tp1,
                                "volume_initial": t.volume_initial,
                                "leg": t.leg,
                                "group_id": t.group_id,
                                "open_ts": t.open_time.replace(tzinfo=timezone.utc).timestamp() if t.open_time else None,
                            }
                            for t in db.query(TradeRecord).filter(TradeRecord.status == "OPEN").all()
                        }
                        time_closed = bot_copilot.manage_smart_trailing_and_partials(
                            MAGIC_NUMBER, get_filling_mode, trade_meta, now=now_ts, close_fn=close_position
                        )
                        for ticket_closed, sym_closed in (time_closed or []):
                            notifier.notify(
                                f"⏱️ #{ticket_closed} ({sym_closed}): cerrada por tiempo a las 8 h (paridad con backtest)."
                            )
                else:
                    # Update simulated positions prices and trailing in demo
                    for pos in simulated_positions:
                        bid, ask = get_simulated_tick(pos["symbol"])
                        cur_p = bid if pos["type"] == "BUY" else ask
                        pos["price_current"] = cur_p
                        mult = CONTRACT_MULTIPLIERS.get(pos["symbol"], 100.0)
                        diff = (cur_p - pos["price_open"]) if pos["type"] == "BUY" else (pos["price_open"] - cur_p)
                        pos["profit"] = round(diff * pos["volume"] * mult, 2)
                        # Breakeven condition
                        if pos["type"] == "BUY" and pos["sl"] >= pos["price_open"]:
                            pos["is_breakeven"] = True
                        elif pos["type"] == "SELL" and pos["sl"] <= pos["price_open"] and pos["sl"] > 0:
                            pos["is_breakeven"] = True

                signals = []
                active_symbols = set()
                if live_mode:
                    try:
                        positions_raw = mt5.positions_get() or []
                        broker_to_watch = {resolve_symbol(w): w for w in WATCHLIST}
                        # Por estrategia: una posición de H-B no ocupa el símbolo para el motor intradía
                        active_symbols = {broker_to_watch.get(p.symbol, p.symbol) for p in positions_raw
                                          if not is_hb_position(p)}
                    except Exception:
                        positions_raw = []
                else:
                    active_symbols = {p["symbol"] for p in simulated_positions}

                for sym in WATCHLIST:
                    if not live_mode:
                        # Sin MT5 solo hay velas aleatorias: nunca generar, registrar ni auto-ejecutar señales con ellas
                        signals.append(offline_signal(sym))
                        continue

                    res = engine.evaluate_symbol(sym)
                    if res:
                        df_m15 = engine._fetch_df(res["broker_symbol"], mt5.TIMEFRAME_M15, 20)
                        res = bot_copilot.enrich_signal_with_bot_telemetry(res, df_m15)
                        res["history"] = history_for(sym, res["score"])
                        res["auto_eligible"] = history_allows_auto(res["history"])

                    if res:
                        env = env_filter.evaluate_environment(sym)
                        res["environment"] = env
                        if env["news_blocked"]:
                            res["reasons"].append(f"⚠️ {env['news_message']}")
                        if not env["session_ok"]:
                            res["reasons"].append("🕒 Fuera de horario operativo de alta volatilidad")
                        try:
                            add_signal_context(res, sym)
                        except Exception as e:
                            print(f"[Context] {sym}: {e}")

                        log_strong_signal_if_new(db, res)
                        signals.append(res)

                        # Ejecución automática si cumple todas las reglas institucionales
                        if (
                            auto_trading_enabled
                            and not risk_status["locked"]
                            and env["allowed"]
                            and res["bot_approved"]
                            and res.get("executable")
                            and estrategias.motor_signal_allowed(stage_of(estrategias.MOTOR),
                                                                 bool(account_state.get("demo")),
                                                                 history_allows_auto(res.get("history")))
                            and estrategias.can_send(stage_of(estrategias.MOTOR), account_state, ALLOW_REAL)[0]
                            and auto_trade_gates_ok(account_state, ALLOW_REAL, bot_paused)
                            and sym not in active_symbols
                            and time.time() >= auto_trade_cooldown.get(sym, 0.0)
                        ):
                            capped, cap_msg = risk_capped_volume(
                                sym, res["broker_symbol"], res["direction"], res["recommended_lot"], res["sl"]
                            )
                            if capped is not None:
                                # Riesgo de la etapa: REAL_MICRO opera al 0,25 % (ensayo y real, al 1 %)
                                sinfo = mt5.symbol_info(res["broker_symbol"])
                                capped = estrategias.scale_volume(capped, stage_of(estrategias.MOTOR),
                                                                  sinfo.volume_min, sinfo.volume_step) if sinfo else None
                                cap_msg = cap_msg if capped is not None else "lote mínimo por encima del riesgo de la etapa"
                            if capped is None:
                                legs, err = [], cap_msg
                            else:
                                legs, err = open_plan(
                                    db, sym, res["broker_symbol"], res["direction"], capped, res["sl"],
                                    res.get("tp1"), res["tp"], res["score"], f"QuantBot {res['score']}"
                                )
                            if legs:
                                active_symbols.add(sym)
                                desc = " + ".join(f"#{r.order} {vol} L ({leg})" for r, vol, leg in legs)
                                bot_copilot.log_event(
                                    f"🚀 LIVE {res['direction']} {sym} @ {legs[0][0].price}: {desc}"
                                    + (f" · ⚠️ {err}" if err else ""),
                                    "EXECUTION"
                                )
                            else:
                                # Sin enfriamiento reintentaría la misma orden rechazada cada 1.5 s
                                auto_trade_cooldown[sym] = time.time() + AUTO_TRADE_RETRY_SECONDS
                                bot_copilot.log_event(f"⛔ Auto-trade {sym} no enviado: {err}", "CRITICAL")

                if live_mode:
                    hb_runner.run(stage_of(estrategias.HB), account_state, ALLOW_REAL,
                                  auto_trade_gates_ok(account_state, ALLOW_REAL, bot_paused) and not risk_status["locked"],
                                  auto_trading_enabled)

            # Prepare telemetry payload
            positions_data = []
            if live_mode:
                acc = mt5.account_info()
                account_payload = {
                    "balance": round(acc.balance, 2) if acc else 0,
                    "equity": round(acc.equity, 2) if acc else 0,
                    "profit": round(acc.profit, 2) if acc else 0,
                    "margin": round(acc.margin, 2) if acc else 0,
                    "free_margin": round(acc.margin_free, 2) if acc else 0
                } if acc else {}
                for p in mt5.positions_get() or []:
                    is_be = (p.type == 0 and p.sl >= p.price_open) or (p.type == 1 and p.sl <= p.price_open and p.sl > 0)
                    positions_data.append({
                        "ticket": p.ticket,
                        "symbol": p.symbol,
                        "type": "BUY" if p.type == 0 else "SELL",
                        "volume": p.volume,
                        "price_open": p.price_open,
                        "price_current": p.price_current,
                        "sl": p.sl,
                        "tp": p.tp,
                        "profit": round(p.profit + p.swap, 2),
                        "is_breakeven": is_be
                    })
            else:
                sim_profit = sum(p["profit"] for p in simulated_positions)
                account_payload = {
                    "balance": round(simulated_account["balance"], 2),
                    "equity": round(simulated_account["balance"] + sim_profit, 2),
                    "profit": round(sim_profit, 2),
                    "margin": round(sum(p["volume"] * 1000 for p in simulated_positions), 2),
                    "free_margin": round(simulated_account["balance"] + sim_profit - sum(p["volume"] * 1000 for p in simulated_positions), 2)
                }
                positions_data = list(simulated_positions)

            motor_auto_now = is_motor_auto_operating(
                auto_trading_enabled, bot_paused, bool(risk_status.get("locked")),
                stage_of(estrategias.MOTOR), account_state, ALLOW_REAL,
            )
            latest_market = {
                "type": "MARKET_UPDATE",
                "mt5_connected": live_mode,
                "mt5_status": "" if live_mode else (mt5_status_message or "Esperando a MetaTrader 5..."),
                "account": account_payload,
                "risk": risk_status,
                "autotrading": auto_trading_enabled,
                "bot_logs": bot_copilot.activity_logs,
                "bot_mode": bot_copilot.mode,
                "signals": sorted(signals, key=lambda x: x["score"], reverse=True),
                "positions": positions_data,
                "verdict": desk_verdict(signals, auto_demo=bool(motor_auto_now and account_state.get("demo"))),
                "account_check": account_state,
                "paused": bot_paused,
                "strategies": strategies_snapshot(),
            }
            await clients.broadcast(latest_market)
            for text, key in signal_alerts(signals, _last_signal_state, auto_operating=motor_auto_now):
                notifier.notify(text, key=key)
            cloud_tick(time.time())
            if time.time() - _last_periodic_check >= PERIODIC_CHECK_SECONDS:
                _last_periodic_check = time.time()
                periodic_checks(_last_periodic_check)
            now = time.time()
            if view_publisher.should_publish(latest_market, now):
                view_publisher.mark_started(now)
                snapshot = dict(latest_market)

                async def send_view(payload=snapshot, ts=now):
                    ok = False
                    try:
                        await asyncio.to_thread(view_publisher.publish, payload)
                        ok = True
                    except Exception as err:
                        print(f"[Vista] No se pudo publicar la lectura del celular: {err}")
                    finally:
                        view_publisher.finish(payload if ok else None, ts)

                asyncio.create_task(send_view())
        except Exception as e:
            print(f"[Scanner Error]: {e}")

        # Latido para el vigilante: lo escribe ESTE bucle, así que si se cuelga deja de actualizarse
        bot_runtime.write_heartbeat(mt5_connected=live_flag)
        if live_flag:
            guardian.write_heartbeat(_common_files_dir)  # y para el EA Guardián, dentro de MetaTrader
        if bot_runtime.stop_requested():
            # Entre dos vueltas, nunca a mitad de una orden: uvicorn cierra igual que con Ctrl+C
            bot_copilot.log_event("⏹️ Parada ordenada solicitada por el vigilante.", "SYSTEM")
            signal.raise_signal(signal.SIGINT)
            return

        await asyncio.sleep(1.5)

def resolve_startup_mode(saved_mode: Optional[str], parity_migrated: bool) -> tuple[str, bool]:
    """Migra una sola vez el antiguo modo por defecto (INSTITUTIONAL, 75+) a PARIDAD (55+, igual que forward.py).
    Si el dueño elige otro modo manualmente después, su elección se conserva en futuros reinicios."""
    if not parity_migrated:
        return ("PARIDAD" if saved_mode in (None, "INSTITUTIONAL") else saved_mode), True
    return saved_mode or "PARIDAD", False


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _instance_lock, auto_trading_enabled, bot_paused, _server_offset_h
    # Antes de tocar MT5: uvicorn arranca el escáner antes de ocupar su puerto, y un segundo motor operaría
    _instance_lock = bot_runtime.acquire_instance_lock()
    if _instance_lock is None:
        raise RuntimeError(
            f"Ya hay otro motor en este PC (puerto {bot_runtime.MOTOR_LOCK_PORT} ocupado): este no se conecta a MT5."
        )
    bot_runtime.clear_stop_request()
    init_db()
    auto_trading_enabled = bool(load_setting("autotrading", False))
    bot_paused = bool(load_setting("paused", False))
    _server_offset_h = int(load_setting("server_offset_h", 2))
    set_server_offset(_server_offset_h)
    strategy_stages.update(estrategias.normalize(load_setting("etapas")))
    startup_mode, needs_migration_save = resolve_startup_mode(
        load_setting("bot_mode"), bool(load_setting("paridad_55_aplicada", False))
    )
    if needs_migration_save:
        save_setting("bot_mode", startup_mode)
        save_setting("paridad_55_aplicada", True)
    bot_copilot.set_mode(startup_mode)
    if auto_trading_enabled:
        bot_copilot.log_event("🤖 Auto-Trading recuperado ACTIVADO tras el reinicio.", "SYSTEM")
    mt5_ok = mt5_initialize()
    if not mt5_ok:
        print(f"[MT5 Info]: MT5 terminal no detectado aún ({mt5.last_error()}). Servidor activo en Modo Simulación.")
        bot_copilot.log_event("🟡 Servidor activo en Modo Demostración Cuantitativa (MT5 desconectado).", "INFO")
    else:
        print("[MT5 Success]: Conectado a terminal de MetaTrader 5.")
        bot_copilot.log_event("🟢 Terminal MetaTrader 5 conectado con éxito.", "SYSTEM")

    scanner_task = asyncio.create_task(market_scanner_loop())
    start_command_poller()
    # Solo al log local: no llenar Telegram con avisos de arranque rutinarios cada vez que inicia el PC o recarga
    print(f"[Motor] En marcha · pausa={bot_paused} · auto-trading={auto_trading_enabled}")
    yield
    scanner_task.cancel()
    if _command_poller is not None:
        _command_poller.stop()
    try:
        mt5.shutdown()
    except Exception:
        pass
    bot_runtime.clear_stop_request()
    if _instance_lock is not None:
        _instance_lock.close()

SERVICE_ID = "mt5-senales"
SERVICE_VERSION = "1.1.0"
LOCAL_PANEL_URL = "http://localhost:5180"

app = FastAPI(title="MT5 Señales API", version=SERVICE_VERSION, lifespan=lifespan)

# Solo el frontend local puede operar. Con "*" cualquier web abierta en el navegador podía
# leer la cuenta por WebSocket o lanzar POST /execute, /close-all... contra el motor local.
ORIGINS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "allowed_origins.local")


def parse_origins_file(text: str) -> tuple[set[str], set[str]]:
    """Una origen por línea. Por defecto solo lectura; con la palabra «operar» al final también envía órdenes."""
    trade: set[str] = set()
    read: set[str] = set()
    for raw in text.splitlines():
        parts = raw.split("#", 1)[0].split()
        if not parts:
            continue
        origin = parts[0].rstrip("/")
        level = parts[1].lower() if len(parts) > 1 else "lectura"
        (trade if level == "operar" else read).add(origin)
    return trade, read - trade


def _origins_from_file() -> tuple[set[str], set[str]]:
    if not os.path.isfile(ORIGINS_FILE):
        return set(), set()
    with open(ORIGINS_FILE, encoding="utf-8") as handle:
        return parse_origins_file(handle.read())


_file_trade, _file_read = _origins_from_file()
TRADE_ORIGINS = {
    o.strip().rstrip("/") for o in os.environ.get(
        "QUANT_ALLOWED_ORIGINS",
        "http://localhost:5180,http://127.0.0.1:5180,http://localhost:4180,http://127.0.0.1:4180",
    ).split(",") if o.strip()
} | _file_trade
READ_ORIGINS = _file_read - TRADE_ORIGINS
ALLOWED_ORIGINS = TRADE_ORIGINS | READ_ORIGINS

def origin_allowed(origin: Optional[str]) -> bool:
    """Lectura (GET y WebSockets). Sin cabecera Origin (curl, scripts locales) se permite."""
    return origin is None or origin in ALLOWED_ORIGINS

def origin_can_trade(origin: Optional[str]) -> bool:
    """Órdenes, cierres, kill switch y cálculos: solo el panel local o un origen marcado «operar»."""
    return origin is None or origin in TRADE_ORIGINS


def access_level(origin: Optional[str], token: Optional[str]) -> Optional[str]:
    """Permiso de una petición: 'operar', 'lectura' o None.

    Sin claves (motor en este PC): decide el origen, como siempre.
    Con claves (motor en un VPS): decide la clave, y además el origen tiene que ser uno conocido."""
    if KEYS.enabled:
        return KEYS.level(token) if origin_allowed(origin) else None
    if origin_can_trade(origin):
        return OPERAR
    return LECTURA if origin_allowed(origin) else None


# Sin clave solo responde /status (identifica el servicio y dice si pide clave), para el panel y los monitores
PUBLIC_PATHS = {"/status"}


@app.middleware("http")
async def reject_foreign_origins(request, call_next):
    # CORS no frena los POST "simples" (sin cuerpo JSON): el navegador los envía igual y solo oculta la respuesta
    if request.method == "OPTIONS":
        return await call_next(request)
    origin = request.headers.get("origin")
    level = access_level(origin, bearer_from_header(request.headers.get("authorization")))
    if KEYS.enabled and level is None and request.url.path not in PUBLIC_PATHS:
        return JSONResponse(status_code=401, content={"detail": "Falta la clave del motor o no es válida"})
    if request.method not in ("GET", "HEAD") and level != OPERAR:
        if level == LECTURA:
            detail = ("Esta clave es de solo lectura" if KEYS.enabled
                      else f"Este panel es de solo lectura. Opera desde {LOCAL_PANEL_URL}")
        else:
            detail = "Origen no permitido"
        return JSONResponse(status_code=403, content={"detail": detail})
    return await call_next(request)


async def accept_websocket(websocket: WebSocket) -> bool:
    """Acepta el WebSocket si el origen (y la clave, con claves activas) lo permiten; si no, lo cierra con 1008."""
    token = bearer_from_subprotocols(websocket.headers.get("sec-websocket-protocol"))
    if access_level(websocket.headers.get("origin"), token) is None:
        await websocket.close(code=1008)
        return False
    # Si el panel mandó el subprotocolo "bearer", hay que devolverlo o el navegador corta la conexión
    await websocket.accept(subprotocol="bearer" if token else None)
    return True

# allow_private_network: Chrome lo pide en el preflight cuando una página https (Vercel) llama a 127.0.0.1
app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(ALLOWED_ORIGINS),
    allow_methods=["*"],
    allow_headers=["*"],
    allow_private_network=True,
)

class ExecuteSignalRequest(BaseModel):
    symbol: str
    direction: str
    volume: float
    sl: float
    tp: float
    tp1: Optional[float] = None
    score: Optional[int] = None

class ModeRequest(BaseModel):
    mode: str

class AutoTradingRequest(BaseModel):
    enabled: bool

@app.websocket("/ws/signals")
async def ws_signals(websocket: WebSocket):
    if not await accept_websocket(websocket):
        return
    clients.connections.append(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        if websocket in clients.connections:
            clients.connections.remove(websocket)

@app.websocket("/ws/chart/{symbol}")
async def websocket_live_chart(websocket: WebSocket, symbol: str, tf: str = "M15"):
    if not await accept_websocket(websocket):
        return
    try:
        while True:
            df = build_chart_dataframe(symbol, tf, bars=210)
            if df is not None and len(df) > 0:
                last = df.iloc[-1]
                t = int(last["time"])
                close_p = float(last["close"])
                high_p = float(last["high"])
                low_p = float(last["low"])

                # In offline demo mode, inject realistic micro-tick movements
                if not is_mt5_live():
                    vol = VOLATILITY.get(symbol, 0.5)
                    decimals = DECIMALS.get(symbol, 2)
                    micro = round(float(np.random.normal(0, vol * 0.12)), decimals)
                    close_p = round(close_p + micro, decimals)
                    high_p = max(high_p, close_p)
                    low_p = min(low_p, close_p)

                await websocket.send_json({
                    "type": "TICK_BAR",
                    "simulated": not is_mt5_live(),
                    "candle": {
                        "time": t,
                        "open": float(last["open"]),
                        "high": high_p,
                        "low": low_p,
                        "close": close_p,
                    },
                    "ema21": {"time": t, "value": float(last["ema21"])},
                    "ema50": {"time": t, "value": float(last["ema50"])},
                    "ema200": {"time": t, "value": float(last["ema200"])},
                })
            await asyncio.sleep(0.5)
    except WebSocketDisconnect:
        pass

@app.get("/candles/{symbol}")
def get_historical_candles(
    symbol: str,
    tf: str = Query("M15", description="M1, M5, M15, H1, H4, D1"),
    bars: int = Query(300, ge=50, le=1500)
):
    df = build_chart_dataframe(symbol, tf, bars)
    if df is None or len(df) == 0:
        raise HTTPException(status_code=404, detail=f"Sin datos para {symbol}")

    candles = []
    ema21_data = []
    ema50_data = []
    ema200_data = []

    for row in df.itertuples():
        t = int(row.time)
        candles.append({
            "time": t,
            "open": float(row.open),
            "high": float(row.high),
            "low": float(row.low),
            "close": float(row.close),
        })
        ema21_data.append({"time": t, "value": float(row.ema21)})
        ema50_data.append({"time": t, "value": float(row.ema50)})
        ema200_data.append({"time": t, "value": float(row.ema200)})

    return {
        "symbol": symbol,
        "timeframe": tf,
        "simulated": not is_mt5_live(),
        "candles": candles,
        "ema21": ema21_data,
        "ema50": ema50_data,
        "ema200": ema200_data,
    }

@app.post("/execute")
def execute_trade(req: ExecuteSignalRequest):
    global next_virtual_ticket
    live = is_mt5_live()

    if not live:
        # Sin MT5 los precios son aleatorios: no abrir posiciones con ellos
        raise HTTPException(status_code=503, detail="MT5 desconectado: no se ejecutan órdenes con precios simulados")
    if kill_switch.state.get("locked", False):
        raise HTTPException(status_code=403, detail="Kill Switch activo: trading bloqueado por pérdida diaria")

    broker_symbol = resolve_symbol(req.symbol)
    if not broker_symbol:
        raise HTTPException(status_code=400, detail=f"{req.symbol} no existe en tu broker")

    # El panel puede mostrar una señal de hace 1,5 s: si la ventana de entrada ya pasó, no se ejecuta un plan viejo
    latest = next((s for s in latest_market.get("signals", []) if s.get("symbol") == req.symbol), None)
    stale = stale_execution_reason(req.direction, latest)
    if stale:
        raise HTTPException(status_code=409, detail=f"Orden no enviada: {stale}")
    # Un doble clic abría dos planes (el doble de riesgo): una posición del bot por símbolo
    if any(p.magic == MAGIC_NUMBER and not is_hb_position(p) for p in (mt5.positions_get(symbol=broker_symbol) or [])):
        raise HTTPException(status_code=409, detail=f"Orden no enviada: ya hay una posición del bot abierta en {req.symbol}")

    capped, cap_msg = risk_capped_volume(req.symbol, broker_symbol, req.direction, req.volume, req.sl)
    if capped is None:
        raise HTTPException(status_code=400, detail=f"Orden no enviada: {cap_msg}")

    with SessionLocal() as db:
        legs, err = open_plan(db, req.symbol, broker_symbol, req.direction, capped, req.sl, req.tp1, req.tp,
                              req.score, "QuantApp Signal")
    if not legs:
        raise HTTPException(status_code=400, detail=f"Orden no enviada: {err}")

    first = legs[0][0]
    ticket, executed_price = first.order, first.price
    volume = round(sum(vol for _, vol, _ in legs), 2)
    notes = [n for n in (cap_msg, err) if n]
    if len(legs) == 2:
        notes.append("dividida en dos órdenes: la mitad cierra sola en TP1 en el broker")
    note = " · ".join(notes) or None

    bot_copilot.log_event(
        f"⚡ Manual: {req.direction.upper()} {volume} en {req.symbol} @ {executed_price} "
        f"(Tickets {', '.join('#' + str(r.order) for r, _, _ in legs)})" + (f" · {note}" if note else ""),
        "TRADE"
    )

    return {
        "status": "ok",
        "ticket": ticket,
        "tickets": [r.order for r, _, _ in legs],
        "executed_price": executed_price,
        "volume": volume,
        "risk_note": note,
        "mode": "LIVE" if live else "DEMO"
    }

@app.post("/close/{ticket}")
def close_single_position(ticket: int):
    live = is_mt5_live()

    if live:
        positions = mt5.positions_get(ticket=ticket)
        if not positions:
            raise HTTPException(status_code=404, detail="Posición no encontrada en MT5")
        
        pos = positions[0]
        sym_info = mt5.symbol_info(pos.symbol)
        tick = mt5.symbol_info_tick(pos.symbol)
        if not sym_info or not tick:
            raise HTTPException(status_code=400, detail="Error de símbolo")

        is_buy = (pos.type == mt5.POSITION_TYPE_BUY)
        req = {
            "action": mt5.TRADE_ACTION_DEAL,
            "position": pos.ticket,
            "symbol": pos.symbol,
            "volume": pos.volume,
            "type": mt5.ORDER_TYPE_SELL if is_buy else mt5.ORDER_TYPE_BUY,
            "price": tick.bid if is_buy else tick.ask,
            "deviation": 25,
            "magic": pos.magic,
            "comment": "Manual Close UI",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": get_filling_mode(pos.symbol)
        }
        r = mt5.order_send(req)
        if not r or r.retcode != mt5.TRADE_RETCODE_DONE:
            err = r.comment if r else mt5.last_error()
            raise HTTPException(status_code=400, detail=f"No se pudo cerrar: {err}")

        bot_copilot.log_event(f"❌ Posición LIVE #{pos.ticket} ({pos.symbol}) cerrada.", "INFO")
        return {"status": "closed", "ticket": ticket}
    else:
        # Close from simulated positions
        pos = next((p for p in simulated_positions if p["ticket"] == ticket), None)
        if not pos:
            raise HTTPException(status_code=404, detail="Posición simulada no encontrada")

        simulated_positions.remove(pos)
        simulated_account["balance"] += pos["profit"]
        with SessionLocal() as db:
            trade = db.query(TradeRecord).filter(TradeRecord.ticket == ticket).first()
            if trade:
                trade.status = "CLOSED"
                trade.profit = pos["profit"]
                trade.close_price = pos["price_current"]
                trade.close_time = datetime.utcnow()
                db.commit()

        bot_copilot.log_event(f"❌ Posición DEMO #{ticket} ({pos['symbol']}) cerrada con PnL: ${pos['profit']}.", "INFO")
        return {"status": "closed", "ticket": ticket, "profit": pos["profit"]}

@app.post("/close-all")
def close_all():
    closed = 0
    if is_mt5_live():
        closed = kill_switch.emergency_close_all()
    else:
        closed = len(simulated_positions)
        total_pnl = sum(p["profit"] for p in simulated_positions)
        simulated_account["balance"] += total_pnl
        with SessionLocal() as db:
            for pos in simulated_positions:
                trade = db.query(TradeRecord).filter(TradeRecord.ticket == pos["ticket"]).first()
                if trade:
                    trade.status = "CLOSED"
                    trade.profit = pos["profit"]
                    trade.close_price = pos["price_current"]
                    trade.close_time = datetime.utcnow()
            db.commit()
        simulated_positions.clear()

    bot_copilot.log_event(f"🚨 Cierre de emergencia ejecutado: {closed} posiciones del bot liquidadas.", "CRITICAL")
    return {"status": "ok", "closed_positions": closed}

@app.post("/bot/mode")
def change_bot_mode(req: ModeRequest):
    res = bot_copilot.set_mode(req.mode)
    save_setting("bot_mode", res["mode"])
    return res

@app.post("/bot/autotrading")
def toggle_autotrading(req: AutoTradingRequest):
    if kill_switch.state.get("locked", False) and req.enabled:
        raise HTTPException(status_code=400, detail="No se puede habilitar: Kill Switch está activo")
    set_autotrading(req.enabled, f"🤖 Auto-Trading {'ACTIVADO ✅' if req.enabled else 'PAUSADO ⏸️'}")
    return {"autotrading": auto_trading_enabled}

@app.post("/risk/reset")
def reset_risk_lock():
    res = kill_switch.reset_lock()
    guardian.request_reset(_common_files_dir)  # el EA Guardián tiene su propio kill switch: también se reinicia
    bot_copilot.log_event("🛡️ Kill Switch reiniciado manualmente.", "SYSTEM")
    return res

@app.get("/history")
def get_trade_history():
    with SessionLocal() as db:
        trades = db.query(TradeRecord).order_by(TradeRecord.id.desc()).limit(50).all()
        return [
            {
                "id": t.id,
                "ticket": t.ticket,
                "symbol": t.symbol,
                "direction": t.direction,
                "volume": t.volume_initial,
                "entry_price": t.entry_price,
                "sl": t.sl_initial,
                "tp": t.tp_initial,
                "score": t.signal_score,
                "status": t.status,
                "profit": t.profit,
                "close_price": t.close_price,
                "open_time": t.open_time.isoformat() if t.open_time else None,
                "close_time": t.close_time.isoformat() if t.close_time else None,
                "leg": t.leg,
                "group_id": t.group_id,
                "r_multiple": t.r_multiple,
                "mae_r": t.mae_r,
                "mfe_r": t.mfe_r,
                "slippage_px": slippage_px(t),
            }
            for t in trades
        ]


def slippage_px(t) -> Optional[float]:
    """Deslizamiento en contra (> 0) o a favor (< 0) entre el precio pedido y el ejecutado."""
    if t.requested_price is None or t.entry_price is None:
        return None
    diff = t.entry_price - t.requested_price
    return round(diff if t.direction == "BUY" else -diff, 6)


@app.get("/journal/stats")
def get_journal_stats():
    """Expectativa en R de las operaciones cerradas frente a la media neta del backtest de cada símbolo."""
    with SessionLocal() as db:
        # La comparación es contra el backtest del motor intradía: H-B se mide aparte (/estrategias)
        rows = db.query(TradeRecord).filter(TradeRecord.status == "CLOSED",
                                            (TradeRecord.strategy != estrategias.HB) | TradeRecord.strategy.is_(None)).all()
        trades = [{"ticket": t.ticket, "symbol": t.symbol, "group_id": t.group_id, "volume": t.volume_initial,
                   "r_multiple": t.r_multiple, "mae_r": t.mae_r, "mfe_r": t.mfe_r, "slippage_px": slippage_px(t)}
                  for t in rows]
    bt = {s: d["nuevo"]["avg_r"] for s, d in ((backtest_results or {}).get("symbols", {})).items() if "nuevo" in d}
    return journal_stats(trades, bt)

def history_for(symbol: str, score: int) -> Optional[dict]:
    """Resultado histórico del plan nuevo para el símbolo y el rango de score de la señal."""
    data = (backtest_results or {}).get("symbols", {}).get(symbol)
    if not data or "nuevo" not in data:
        return None
    nuevo = data["nuevo"]
    bucket = backtest.score_bucket(score)
    b = nuevo.get("by_bucket", {}).get(bucket, {})
    split = nuevo.get("split", {})
    old, recent = split.get("antiguo", {}), split.get("reciente", {})
    return {
        "period": data.get("period"),
        "bucket": bucket,
        "bucket_n": b.get("n", 0),
        "bucket_win_rate": b.get("win_rate", 0.0),
        "bucket_avg_r": b.get("avg_r", 0.0),
        "symbol_n": nuevo.get("n", 0),
        "symbol_win_rate": nuevo.get("win_rate", 0.0),
        "symbol_avg_r": nuevo.get("avg_r", 0.0),
        "symbol_profit_factor": nuevo.get("profit_factor"),
        "symbol_t_stat": nuevo.get("t_stat"),
        "old_n": old.get("n", 0),
        "old_avg_r": old.get("avg_r", 0.0),
        "recent_n": recent.get("n", 0),
        "recent_avg_r": recent.get("avg_r", 0.0),
    }


AUTO_MIN_TRADES = 30      # en cada tramo (antiguo 60% y reciente 40% del periodo)
AUTO_MIN_AVG_R = 0.05     # en cada tramo
AUTO_MIN_T_STAT = 2.0     # sobre el total del periodo

def history_allows_auto(history: Optional[dict]) -> bool:
    """El auto-trading solo opera símbolos cuya ventaja se sostiene en ambos tramos del backtest y es
    estadísticamente distinguible de 0R. Sin datos de tramos o de t (resultados antiguos) no se habilita."""
    if not history:
        return False
    t = history.get("symbol_t_stat")
    return (
        history.get("old_n", 0) >= AUTO_MIN_TRADES
        and history.get("recent_n", 0) >= AUTO_MIN_TRADES
        and history.get("old_avg_r", 0.0) >= AUTO_MIN_AVG_R
        and history.get("recent_avg_r", 0.0) >= AUTO_MIN_AVG_R
        and t is not None
        and t >= AUTO_MIN_T_STAT
    )


@app.get("/backtest")
def get_backtest():
    return {"running": backtest_running, "results": backtest_results}


@app.post("/backtest/run")
async def run_backtest_endpoint(days: int = Query(backtest.DEFAULT_DAYS, ge=30, le=365)):
    global backtest_results, backtest_running
    if not is_mt5_live():
        raise HTTPException(status_code=503, detail="MT5 desconectado: el backtest necesita el historial real")
    if backtest_running:
        raise HTTPException(status_code=409, detail="Ya hay un backtest en curso")
    backtest_running = True
    bot_runtime.write_heartbeat(grace_seconds=bot_runtime.LONG_TASK_GRACE_SECONDS, mt5_connected=True)
    try:
        # En el hilo del escáner a propósito: evita llamadas simultáneas a MT5 desde dos hilos (pausa ~15 s)
        backtest_results = backtest.run_backtest(WATCHLIST, days)
        bot_copilot.log_event(f"📊 Backtest de {days} días actualizado", "SYSTEM")
        return {"running": False, "results": backtest_results}
    finally:
        backtest_running = False


@app.get("/forward")
def get_forward():
    """Prueba a futuro en sombra (reglas congeladas, sin órdenes): último cálculo guardado."""
    return {"running": backtest_running, "config": forward.load_config(), "results": forward.load_results()}


@app.post("/forward/run")
async def run_forward_endpoint():
    global backtest_running
    if not is_mt5_live():
        raise HTTPException(status_code=503, detail="MT5 desconectado: la prueba a futuro necesita el historial real")
    if forward.load_config() is None:
        raise HTTPException(status_code=409, detail="Las reglas aún no están congeladas (python forward.py freeze)")
    if backtest_running:
        raise HTTPException(status_code=409, detail="Ya hay un cálculo en curso")
    backtest_running = True
    bot_runtime.write_heartbeat(grace_seconds=bot_runtime.LONG_TASK_GRACE_SECONDS, mt5_connected=True)
    try:
        # Igual que el backtest: en el hilo del escáner para no llamar a MT5 desde dos hilos a la vez
        results = forward.run(mt5)
        bot_copilot.log_event("🧪 Prueba a futuro en sombra actualizada", "SYSTEM")
        return {"running": False, "config": forward.load_config(), "results": results}
    finally:
        backtest_running = False


@app.get("/view-access")
def view_access(request: Request):
    """La clave del celular. Solo el panel local de este PC puede pedirla."""
    origin = request.headers.get("origin")
    if origin not in ("http://localhost:5180", "http://127.0.0.1:5180"):
        raise HTTPException(status_code=404, detail="No disponible")
    return {"panel": "https://mt5-signals.vercel.app", "token": view_relay.ensure_view_token()}


@app.get("/market")
def get_market():
    """Misma foto que el WebSocket. Sirve si el navegador bloquea ws:// desde una página https."""
    if latest_market:
        return latest_market
    return {
        "type": "MARKET_UPDATE",
        "mt5_connected": is_mt5_live(),
        "mt5_status": "" if is_mt5_live() else (mt5_status_message or "Esperando a MetaTrader 5..."),
        "account": {"balance": 0.0, "equity": 0.0, "profit": 0.0, "margin": 0.0, "free_margin": 0.0},
        "risk": {
            "locked": False,
            "starting_balance": 0.0,
            "current_equity": 0.0,
            "current_balance": 0.0,
            "daily_pnl": 0.0,
            "daily_pnl_pct": 0.0,
            "lock_reason": "",
            "max_daily_loss_pct": kill_switch.max_daily_loss_pct,
        },
        "autotrading": auto_trading_enabled,
        "bot_logs": bot_copilot.activity_logs,
        "bot_mode": bot_copilot.mode,
        "signals": [],
        "positions": [],
    }


class StageRequest(BaseModel):
    etapa: str


@app.get("/estrategias")
def get_strategies():
    """Etapa de cada estrategia, si puede enviar órdenes con la cuenta conectada y su resultado en vivo."""
    return strategies_snapshot()


@app.post("/estrategias/{strategy}/etapa")
def change_strategy_stage(strategy: str, req: StageRequest):
    """Solo el panel con permiso de operar llega aquí (middleware). Subir exige las condiciones de la etapa."""
    ok, why = request_stage(strategy, req.etapa.upper())
    if not ok:
        raise HTTPException(status_code=409, detail=why)
    return strategies_snapshot()


@app.get("/status")
def get_status(request: Request):
    level = access_level(request.headers.get("origin"), bearer_from_header(request.headers.get("authorization")))
    public = {
        "service": SERVICE_ID,
        "version": SERVICE_VERSION,
        "status": "online",
        "auth_required": KEYS.enabled,
        "authenticated": level is not None,
        "can_trade": level == OPERAR,
        "local_panel": LOCAL_PANEL_URL,
    }
    if level is None:
        # Sin clave válida: solo lo justo para que el panel pida la clave y un monitor sepa que el motor vive
        return public
    live = is_mt5_live()
    return {
        **public,
        "mt5_status": "" if live else (mt5_status_message or "Esperando a MetaTrader 5..."),
        "mt5_connected": live,
        "mode": "LIVE" if live else "DEMO",
        "watchlist": WATCHLIST,
        "magic": MAGIC_NUMBER,
        "autotrading": auto_trading_enabled,
        "bot_mode": bot_copilot.mode,
        "account_check": account_state,
        "paused": bot_paused,
        "telegram": notifier.enabled,
        "nube": {"activa": cloud.enabled, "ultimo_envio": cloud.last_sync or None, "error": cloud.last_error},
        "strategies": {s: v["stage"] for s, v in strategy_stages.items()},
    }
