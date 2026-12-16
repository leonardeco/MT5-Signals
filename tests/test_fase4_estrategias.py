"""Fase 4 del plan: etapas por estrategia y ejecutor de H-B."""
import os
import sys
from datetime import date, datetime, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import estrategias as E  # noqa: E402
import execution  # noqa: E402
import hb_executor as HBX  # noqa: E402
import main  # noqa: E402
import news_filter  # noqa: E402
import quant_bot_copilot  # noqa: E402
from research.hipotesis.h_b import HOLD, LOOKBACK, tsmom_trades  # noqa: E402

DEMO = {"known": True, "demo": True, "algo_trading": True}
REALACC = {"known": True, "demo": False, "algo_trading": True}


# ---------------------------------------------------------------- etapas

def test_normalize_defaults_to_sombra_and_ignores_garbage():
    st = E.normalize({"MOTOR": {"stage": "ENSAYO_DEMO", "since": "x"}, "H-B": {"stage": "VOLAR"}})
    assert st["MOTOR"]["stage"] == "ENSAYO_DEMO" and st["H-B"]["stage"] == "SOMBRA"
    assert E.normalize(None)["MOTOR"]["stage"] == "SOMBRA"


@pytest.mark.parametrize("stage,account,allow_real,ok", [
    ("SOMBRA", DEMO, True, False),
    ("ENSAYO_DEMO", DEMO, False, True),
    ("ENSAYO_DEMO", REALACC, True, False),     # el ensayo nunca opera en real
    ("REAL_MICRO", REALACC, False, False),     # real sin MT5_ALLOW_REAL
    ("REAL_MICRO", REALACC, True, True),
    ("REAL", {"known": False}, True, False),
])
def test_can_send(stage, account, allow_real, ok):
    assert E.can_send(stage, account, allow_real)[0] is ok


@pytest.mark.parametrize("stage,demo,history_ok,ok", [
    ("SOMBRA", True, True, False),
    ("ENSAYO_DEMO", True, False, True),    # constitución 1: en demo y ensayo no exige la puerta
    ("ENSAYO_DEMO", False, True, False),
    ("REAL_MICRO", False, False, False),   # en real, siempre la puerta del backtest
    ("REAL", False, True, True),
])
def test_motor_signal_allowed(stage, demo, history_ok, ok):
    assert E.motor_signal_allowed(stage, demo, history_ok) is ok


def test_degradation_needs_sample_and_clear_shortfall():
    assert not E.degraded([-1.0] * 19, expected_r=0.0)                  # n < 20
    assert E.degraded([-1.0, -0.8] * 10, expected_r=0.0)                # claramente peor
    assert not E.degraded([1.0, -1.0] * 10, expected_r=0.0)             # ruido alrededor de lo esperado


def test_transition_rules():
    kw = dict(allow_real=True, evidence_ok=True, live_rs=[0.1] * 30, expected_r=0.0)
    assert E.check_transition("SOMBRA", "ENSAYO_DEMO", demo=True, **kw)[0]
    assert not E.check_transition("SOMBRA", "ENSAYO_DEMO", demo=False, **kw)[0]
    assert E.check_transition("REAL", "SOMBRA", demo=False, **kw)[0]
    assert not E.check_transition("SOMBRA", "REAL_MICRO", demo=False, **kw)[0]           # no se saltan etapas
    assert E.check_transition("ENSAYO_DEMO", "REAL_MICRO", demo=False, **kw)[0]
    for change, why in [({"evidence_ok": False}, "evidencia"), ({"allow_real": False}, "MT5_ALLOW_REAL"),
                        ({"live_rs": [0.1] * 29}, "30 planes"), ({"live_rs": [-1.0, -0.9] * 15}, "peor")]:
        ok, msg = E.check_transition("ENSAYO_DEMO", "REAL_MICRO", demo=False, **{**kw, **change})
        assert not ok and why in msg


def test_hb_evidence_gate():
    good = {"H-B": {"n": 30, "avg_r": 0.1, "t_stat": 2.1}, "reglas_modificadas": []}
    assert E.hb_evidence_ok(good)
    assert not E.hb_evidence_ok({**good, "reglas_modificadas": ["setups.py"]})
    assert not E.hb_evidence_ok({"H-B": {"n": 5, "avg_r": -0.2, "t_stat": -0.3}})
    assert not E.hb_evidence_ok(None)


@pytest.mark.parametrize("vol,stage,expected", [(1.0, "ENSAYO_DEMO", 1.0), (1.0, "REAL_MICRO", 0.25),
                                                (0.03, "REAL_MICRO", None), (1.0, "SOMBRA", None)])
def test_scale_volume(vol, stage, expected):
    assert E.scale_volume(vol, stage, 0.01, 0.01) == expected


# ---------------------------------------------------------------- H-B: misma rejilla y señal que el backtest

def synthetic_d1(n=800, seed=7):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0002, 0.01, n)))
    t0 = datetime(2020, 1, 1, tzinfo=timezone.utc).timestamp()
    return pd.DataFrame({"time": t0 + np.arange(n) * 86400, "open": close * (1 + rng.normal(0, 0.001, n)),
                         "high": close * 1.01, "low": close * 0.99, "close": close, "spread": 0})


def test_rebalance_days_and_directions_match_frozen_backtest(monkeypatch):
    import research.hipotesis.h_b as hb
    monkeypatch.setattr(hb, "swap_cost_px_per_night", lambda *a, **k: 0.0)  # el swap no cambia rejilla ni dirección
    df = synthetic_d1()
    trades = tsmom_trades(df, "EURUSD", {"point": 0.00001})
    backtest = {int(t["t"]): t["dir"] for t in trades}
    executor = {}
    close = df["close"].to_numpy()
    for k in range(len(df) - 1):
        plan = HBX.rebalance_plan(close[:k + 1])   # cierres hasta ayer (k); hoy es k+1
        if plan and plan["direction"] and k + 1 + HOLD < len(df):
            executor[int(df["time"].iloc[k + 1])] = plan["direction"]
    assert executor == backtest and len(backtest) > 10


def test_current_period_start():
    assert HBX.current_period_start(LOOKBACK) is None
    n = LOOKBACK + 1 + 5          # 5 sesiones después de la entrada
    assert HBX.current_period_start(n) == LOOKBACK + 1


def test_levels_stop_at_3r_and_reference_at_1r():
    assert HBX.levels("BUY", 100.0, 2.0) == (94.0, 98.0)
    assert HBX.levels("SELL", 100.0, 2.0) == (106.0, 102.0)


# ---------------------------------------------------------------- H-B: ejecutor con un MT5 falso

class FakeMT5:
    TIMEFRAME_D1 = 16408
    ORDER_TYPE_BUY, ORDER_TYPE_SELL = 0, 1

    def __init__(self, today_ts, positions=None, balance=100_000.0):
        self.today_ts = int(today_ts)
        self.positions = list(positions or [])
        self.balance = balance

    def copy_rates_from_pos(self, broker, tf, start, count):
        return np.array([(self.today_ts,)], dtype=[("time", "i8")])

    def symbol_info_tick(self, broker):
        return SimpleNamespace(time=self.today_ts + 2 * 3600, bid=1.1, ask=1.1002)

    def symbol_info(self, broker):
        return SimpleNamespace(volume_min=0.01, volume_step=0.01)

    def account_info(self):
        return SimpleNamespace(balance=self.balance)

    def positions_get(self, symbol=None):
        return [p for p in self.positions if p.symbol == symbol]

    def order_calc_profit(self, order_type, broker, volume, price, close_price):
        return -abs(price - close_price) * 100_000 * volume


def make_executor(df, mt5, sent, closed, recorded, notes):
    def send(broker, direction, volume, sl, tp, magic, comment, require_tp=True):
        sent.append({"direction": direction, "volume": volume, "sl": sl, "tp": tp, "comment": comment,
                     "require_tp": require_tp})
        return SimpleNamespace(order=77, price=1.1002, request=SimpleNamespace(price=1.1002)), None, volume

    def close(position, comment):
        closed.append(position.ticket)
        return SimpleNamespace(price=1.1), None

    return HBX.HBExecutor(
        mt5=mt5, download_rates=lambda m, s, tf: df, resolve_symbol=lambda s: s, send_market_order=send,
        close_position=close, record_trade=lambda *a: recorded.append(a), notify=lambda t, key=None: notes.append(t),
        magic=202605, symbols=("EURUSD",), clock=lambda: 1e12,
    )


def closed_upto_rebalance(direction_up=True):
    """Historial cerrado que termina justo en un punto de la rejilla (hoy = día de rebalanceo)."""
    n = LOOKBACK + 1 + 3 * HOLD   # último índice cerrado = LOOKBACK + 3·HOLD
    close = np.linspace(1.0, 1.2 if direction_up else 0.8, n) * (1 + 0.002 * np.sin(np.arange(n)))
    t0 = datetime(2023, 1, 2, tzinfo=timezone.utc).timestamp()
    df = pd.DataFrame({"time": t0 + np.arange(n) * 86400, "close": close, "open": close})
    today = df["time"].iloc[-1] + 86400
    return df, today


def pos(ticket, comment, symbol="EURUSD", magic=202605):
    return SimpleNamespace(ticket=ticket, comment=comment, symbol=symbol, magic=magic, type=0, volume=0.5)


def run(executor, stage="ENSAYO_DEMO", account=DEMO, gates=True, auto=True):
    return executor.run(stage, account, False, gates, auto)


def test_rebalance_day_opens_with_1pct_risk_and_3r_stop():
    df, today = closed_upto_rebalance(True)
    sent, closed, recorded, notes = [], [], [], []
    ex = make_executor(df, FakeMT5(today), sent, closed, recorded, notes)
    run(ex)
    assert len(sent) == 1 and sent[0]["direction"] == "BUY" and sent[0]["require_tp"] is False and sent[0]["tp"] == 0.0
    day = datetime.fromtimestamp(today, timezone.utc).date()
    assert sent[0]["comment"] == f"H-B {day.isoformat()}"
    sym, direction, vol, result, sl_ref = recorded[0]
    r_px = 1.1002 - sl_ref
    assert sent[0]["sl"] == pytest.approx(1.1002 - 3 * r_px)        # stop de emergencia a 3R
    assert vol * r_px * 100_000 == pytest.approx(1000, rel=0.02)     # 1R ≈ 1 % de 100 000
    run(ex)
    assert len(sent) == 1   # idempotente: no abre dos veces el mismo día


def test_rebalance_day_closes_previous_period_first():
    df, today = closed_upto_rebalance(True)
    old = pos(5, "H-B 2020-01-01")
    sent, closed, recorded, notes = [], [], [], []
    run(make_executor(df, FakeMT5(today, [old]), sent, closed, recorded, notes))
    assert closed == [5] and len(sent) == 1


def test_position_of_today_survives_a_restart():
    df, today = closed_upto_rebalance(True)
    day = datetime.fromtimestamp(today, timezone.utc).date()
    mine = pos(9, f"H-B {day.isoformat()}")
    sent, closed, recorded, notes = [], [], [], []
    run(make_executor(df, FakeMT5(today, [mine]), sent, closed, recorded, notes))
    assert sent == [] and closed == []


def test_sombra_measures_but_never_sends():
    df, today = closed_upto_rebalance(True)
    sent, closed, recorded, notes = [], [], [], []
    ex = make_executor(df, FakeMT5(today), sent, closed, recorded, notes)
    run(ex, stage="SOMBRA")
    assert sent == [] and "sin enviar" in ex.status["EURUSD"]["estado"]


@pytest.mark.parametrize("gates,auto", [(False, True), (True, False)])
def test_pause_or_switch_blocks_and_rechecks_later(gates, auto):
    df, today = closed_upto_rebalance(True)
    sent, closed, recorded, notes = [], [], [], []
    ex = make_executor(df, FakeMT5(today), sent, closed, recorded, notes)
    run(ex, gates=gates, auto=auto)
    assert sent == [] and "EURUSD" not in ex.done and "EURUSD" in ex.retry_at


def test_missed_entry_is_not_chased_but_expired_period_is_closed():
    df, today = closed_upto_rebalance(True)
    df = pd.concat([df, df.tail(1).assign(time=today)], ignore_index=True)   # pasó el día de rebalanceo
    later = today + 86400
    stale = pos(3, "H-B 2020-01-01")
    sent, closed, recorded, notes = [], [], [], []
    run(make_executor(df, FakeMT5(later, [stale]), sent, closed, recorded, notes))
    assert closed == [3] and sent == []


def test_waits_until_one_am_server_time():
    df, today = closed_upto_rebalance(True)
    mt5 = FakeMT5(today)
    mt5.symbol_info_tick = lambda b: SimpleNamespace(time=int(today) + 600, bid=1.1, ask=1.1002)  # 00:10
    sent, closed, recorded, notes = [], [], [], []
    run(make_executor(df, mt5, sent, closed, recorded, notes))
    assert sent == []


def test_other_magic_or_comment_is_never_touched():
    df, today = closed_upto_rebalance(True)
    manual = pos(1, "H-B 2020-01-01", magic=0)
    motor = pos(2, "QuantBot 80 TP1")
    sent, closed, recorded, notes = [], [], [], []
    run(make_executor(df, FakeMT5(today, [manual, motor]), sent, closed, recorded, notes))
    assert closed == []


# ---------------------------------------------------------------- integración

def test_order_without_tp_only_when_asked():
    assert execution.validate_levels("BUY", 1.1, 1.09, 0.0, 0.0) == "La orden necesita Stop Loss y Take Profit"
    assert execution.validate_levels("BUY", 1.1, 1.09, 0.0, 0.0, require_tp=False) is None
    assert execution.validate_levels("SELL", 1.1, 1.11, 0.0, 0.0, require_tp=False) is None
    assert execution.validate_levels("BUY", 1.1, 1.11, 0.0, 0.0, require_tp=False)  # SL del lado equivocado
    assert execution.validate_levels("BUY", 1.1, 0.0, 0.0, 0.0, require_tp=False) == "La orden necesita Stop Loss"


def test_exposure_ignores_hb_positions(monkeypatch):
    positions = [SimpleNamespace(symbol=s, comment="H-B 2026-12-10") for s in ("EURUSD", "GBPUSD", "USDJPY")]
    monkeypatch.setattr(news_filter.mt5, "positions_get", lambda: positions)
    f = news_filter.MarketEnvironmentFilter(fetch=lambda: [], clock=lambda: 0)
    assert f.evaluate_environment("EURUSD")["correlation_ok"]
    positions.append(SimpleNamespace(symbol="GBPUSD", comment="QuantBot 80 TP1"))
    positions.append(SimpleNamespace(symbol="USDJPY", comment="QuantBot 80 TP1"))
    assert not f.evaluate_environment("EURUSD")["correlation_ok"]   # USD ya tiene 2 del motor


def test_copilot_leaves_hb_positions_alone(monkeypatch):
    calls = []
    hb_pos = SimpleNamespace(ticket=1, symbol="EURUSD", comment="H-B 2026-12-10", sl=1.0, type=0, volume=1.0,
                             price_open=1.1, price_current=1.3, tp=0.0)
    monkeypatch.setattr(quant_bot_copilot.mt5, "positions_get", lambda magic=None: [hb_pos])
    monkeypatch.setattr(quant_bot_copilot.mt5, "symbol_info", lambda s: calls.append("symbol_info"))
    monkeypatch.setattr(quant_bot_copilot.mt5, "order_send", lambda r: calls.append(r))
    quant_bot_copilot.QuantBotCopilot().manage_smart_trailing_and_partials(202605, None, {1: {"leg": "HB"}})
    assert calls == []


def test_stage_endpoint_promotes_to_ensayo_only_on_demo(monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(main, "strategy_stages", E.normalize(None))
    monkeypatch.setattr(main, "live_r_since", lambda s, since: [])
    monkeypatch.setattr(main, "notifier", SimpleNamespace(notify=lambda *a, **k: True, enabled=False))
    client = TestClient(main.app)
    h = {"origin": "http://localhost:5180"}
    monkeypatch.setattr(main, "account_state", {**REALACC})
    r = client.post("/estrategias/H-B/etapa", json={"etapa": "ensayo_demo"}, headers=h)
    assert r.status_code == 409 and "demo" in r.json()["detail"]
    monkeypatch.setattr(main, "account_state", {**DEMO})
    r = client.post("/estrategias/H-B/etapa", json={"etapa": "ENSAYO_DEMO"}, headers=h)
    assert r.status_code == 200 and r.json()["H-B"]["stage"] == "ENSAYO_DEMO" and r.json()["H-B"]["can_send"]
    assert main.load_setting("etapas")["H-B"]["stage"] == "ENSAYO_DEMO"     # persistido (base aislada)
    r = client.post("/estrategias/H-B/etapa", json={"etapa": "REAL"}, headers=h)
    assert r.status_code == 409
    assert client.post("/estrategias/XYZ/etapa", json={"etapa": "SOMBRA"}, headers=h).status_code == 409


def test_stage_endpoint_needs_trade_permission():
    from fastapi.testclient import TestClient
    r = TestClient(main.app).post("/estrategias/H-B/etapa", json={"etapa": "SOMBRA"},
                                  headers={"origin": "https://sitio-ajeno.example"})
    assert r.status_code == 403


def test_degradation_demotes_automatically(monkeypatch):
    monkeypatch.setattr(main, "strategy_stages", E.normalize({"MOTOR": {"stage": "ENSAYO_DEMO"}}))
    monkeypatch.setattr(main, "live_r_since", lambda s, since: [-1.0, -0.9] * 10 if s == "MOTOR" else [])
    monkeypatch.setattr(main, "notifier", SimpleNamespace(notify=lambda *a, **k: True, enabled=False))
    main.check_degradation()
    assert main.strategy_stages["MOTOR"]["stage"] == "SOMBRA" and "degradación" in main.strategy_stages["MOTOR"]["reason"]


# ---------------------------------------------------------------- aviso del día antes del rebalanceo

def test_sessions_to_rebalance_matches_the_executor_grid():
    close = np.linspace(1.0, 1.2, LOOKBACK + 1 + 3 * HOLD + HOLD)
    for n in range(LOOKBACK + 2, len(close)):
        left = HBX.sessions_to_rebalance(n)
        if left == 1:
            # con una vela cerrada más (mañana), el ejecutor ve día de rebalanceo
            assert HBX.rebalance_plan(close[:n + 1]) is not None
        if left is not None and left > 1:
            assert HBX.rebalance_plan(close[:n + 1]) is None


def test_reminder_window_in_local_time():
    status = {"US100": {"sesiones_para_rebalanceo": 1, "hoy_servidor": "2026-12-18", "offset_servidor_h": 2},
              "EURUSD": {"sesiones_para_rebalanceo": 7, "hoy_servidor": "2026-12-18", "offset_servidor_h": 2}}
    text, key = HBX.rebalance_reminder(status, local_utc_offset_h=-5)     # Colombia
    assert key == "2026-12-18" and "US100" in text and "EURUSD" not in text
    # viernes 18 → la próxima sesión es el lunes 21; 01:00 servidor (UTC+2) = 18:00 del domingo en Colombia
    assert "sesión del 21/12" in text and "domingo 20/12 18:00" in text and "lunes 21/12 15:00" in text


def test_no_reminder_without_rebalance_tomorrow():
    assert HBX.rebalance_reminder({"XAUUSD": {"sesiones_para_rebalanceo": 3, "hoy_servidor": "2026-12-18"}}, -5) is None
    assert HBX.rebalance_reminder({}, -5) is None


def test_live_r_is_the_volume_weighted_average_of_the_legs(tmp_path, monkeypatch):
    """Regresión 15-dic: se sumaban las R de las patas y un plan de dos patas valía el doble."""
    from datetime import datetime
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    import database
    eng = create_engine(f"sqlite:///{tmp_path / 'r.db'}")
    database.Base.metadata.create_all(bind=eng)
    factory = sessionmaker(bind=eng)
    with factory() as db:
        for ticket, group, r, vol in ((1, 1, 1.07, 0.5), (2, 1, 0.0, 0.5),        # TP1 + breakeven
                                      (3, 3, -1.0, 0.1), (4, 3, -1.0, 0.1),       # stop completo
                                      (5, None, 0.5, 0.2)):                       # orden única
            db.add(database.TradeRecord(ticket=ticket, symbol="X", direction="BUY", status="CLOSED", r_multiple=r,
                                        volume_initial=vol, group_id=group, strategy="MOTOR",
                                        close_time=datetime(2026, 12, 14, 12, 0)))
        db.commit()
    monkeypatch.setattr(main, "SessionLocal", factory)
    rs = sorted(main.live_r_since("MOTOR", None))
    assert rs == pytest.approx([-1.0, 0.5, 0.535])
