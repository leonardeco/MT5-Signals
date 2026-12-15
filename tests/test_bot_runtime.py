"""Fase 1 del plan: motor desatendido (latido, instancia única, cuenta, estado persistente y vigilante)."""
import os
import sys
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot_runtime  # noqa: E402
import database  # noqa: E402
import main  # noqa: E402
import vigilante  # noqa: E402

MT5 = SimpleNamespace(ACCOUNT_TRADE_MODE_DEMO=0, ACCOUNT_TRADE_MODE_REAL=2,
                      ACCOUNT_MARGIN_MODE_RETAIL_NETTING=0, ACCOUNT_MARGIN_MODE_RETAIL_HEDGING=2)


def account(demo=True, hedging=True, expert=True, login=116947655):
    return SimpleNamespace(login=login, trade_mode=0 if demo else 2, margin_mode=2 if hedging else 0,
                           trade_expert=expert)


def terminal(algo=True):
    return SimpleNamespace(trade_allowed=algo)


# ---------------------------------------------------------------- latido

def test_heartbeat_roundtrip_is_atomic_json(tmp_path):
    path = tmp_path / "latido.json"
    bot_runtime.write_heartbeat(path, grace_seconds=30, mt5_connected=True, now=1000.0)
    hb = bot_runtime.read_heartbeat(path)
    assert hb["ts"] == 1000.0 and hb["grace_until"] == 1030.0 and hb["mt5_connected"] is True
    assert not path.with_suffix(".tmp").exists()


def test_missing_or_corrupt_heartbeat_reads_as_none(tmp_path):
    assert bot_runtime.read_heartbeat(tmp_path / "no.json") is None
    bad = tmp_path / "bad.json"
    bad.write_text("{a medias", encoding="utf-8")
    assert bot_runtime.read_heartbeat(bad) is None


@pytest.mark.parametrize("hb,now,expected_hung", [
    ({"ts": 1000, "grace_until": 1000}, 1100, False),   # latido reciente
    ({"ts": 1000, "grace_until": 1000}, 1181, True),    # 181 s sin latido con tolerancia 180
    ({"ts": 1000, "grace_until": 1900}, 2000, False),   # prórroga de un backtest
    ({"ts": 1000, "grace_until": 1900}, 2081, True),    # prórroga agotada
])
def test_heartbeat_overdue(hb, now, expected_hung):
    assert (bot_runtime.heartbeat_overdue(hb, started_at=900, now=now, stale_seconds=180,
                                          startup_grace=120) > 0) is expected_hung


def test_heartbeat_from_previous_process_does_not_count():
    old = {"ts": 500, "grace_until": 500}
    # arrancó en 1000: sin latido propio, el plazo es 1000 + 120 de arranque + 180 de tolerancia
    assert bot_runtime.heartbeat_overdue(old, 1000, 1299, 180, 120) <= 0
    assert bot_runtime.heartbeat_overdue(old, 1000, 1301, 180, 120) > 0
    assert bot_runtime.heartbeat_overdue(None, 1000, 1301, 180, 120) > 0


# ---------------------------------------------------------------- una sola instancia

def test_second_instance_cannot_take_the_lock():
    port = 47899
    first = bot_runtime.acquire_instance_lock(port)
    assert first is not None
    try:
        assert bot_runtime.acquire_instance_lock(port) is None
        assert bot_runtime.port_in_use(port)
    finally:
        first.close()
    again = bot_runtime.acquire_instance_lock(port)
    assert again is not None
    again.close()


def test_stop_request_file(tmp_path):
    f = tmp_path / ".detener_motor"
    assert not bot_runtime.stop_requested(f)
    f.touch()
    assert bot_runtime.stop_requested(f)
    bot_runtime.clear_stop_request(f)
    assert not bot_runtime.stop_requested(f)


# ---------------------------------------------------------------- cuenta

def test_hedging_demo_with_algo_trading_allows_everything():
    st = bot_runtime.account_check(account(), terminal(), MT5)
    assert st["known"] and st["demo"] and st["hedging"] and st["algo_trading"] and st["split_allowed"]
    assert st["warnings"] == []


def test_netting_account_disables_split_and_warns():
    st = bot_runtime.account_check(account(hedging=False), terminal(), MT5)
    assert st["split_allowed"] is False
    assert any("netting" in w for w in st["warnings"])


@pytest.mark.parametrize("term,acc", [(terminal(algo=False), account()), (terminal(), account(expert=False))])
def test_algo_trading_off_is_detected(term, acc):
    st = bot_runtime.account_check(acc, term, MT5)
    assert st["algo_trading"] is False and any("Algo Trading" in w for w in st["warnings"])


def test_unknown_account_is_most_restrictive():
    st = bot_runtime.account_check(None, None, MT5)
    assert st["known"] is False and st["algo_trading"] is False and st["split_allowed"] is False


@pytest.mark.parametrize("acc,term,allow_real,ok", [
    (account(), terminal(), False, True),
    (account(demo=False), terminal(), False, False),   # real sin MT5_ALLOW_REAL
    (account(demo=False), terminal(), True, True),
    (account(), terminal(algo=False), False, False),
])
def test_auto_trade_account_gate(acc, term, allow_real, ok):
    assert main.auto_trade_account_ok(bot_runtime.account_check(acc, term, MT5), allow_real) is ok


def test_auto_trade_gate_refuses_unknown_account():
    assert main.auto_trade_account_ok(bot_runtime.account_check(None, None, MT5), True) is False


# ---------------------------------------------------------------- planes en netting

class FakeDB:
    def __init__(self):
        self.rows = []

    def add(self, row):
        self.rows.append(row)

    def commit(self):
        pass


@pytest.fixture
def capture_send(monkeypatch):
    sent = {}

    def fake_send(broker_symbol, direction, volume, sl, tp1, tp2, magic, comment):
        sent["tp1"] = tp1
        r = SimpleNamespace(order=901, price=1.1, request=SimpleNamespace(price=1.1))
        return [(r, volume, "UNICA")], None

    monkeypatch.setattr(main, "send_plan_orders", fake_send)
    return sent


@pytest.mark.parametrize("state,expected_tp1", [
    ({"hedging": True}, 1.105),
    ({"hedging": None}, 1.105),   # cuenta aún sin leer: comportamiento anterior
    ({"hedging": False}, None),   # netting: una sola orden
])
def test_open_plan_splits_only_when_account_is_not_netting(monkeypatch, capture_send, state, expected_tp1):
    monkeypatch.setattr(main, "account_state", state)
    db = FakeDB()
    legs, err = main.open_plan(db, "EURUSD", "EURUSD", "BUY", 0.2, 1.09, 1.105, 1.12, 80, "test")
    assert capture_send["tp1"] == expected_tp1 and err is None
    # la pata única guarda el TP1 del plan para que la app haga el parcial
    assert db.rows[0].tp1 == 1.105 and db.rows[0].leg == "UNICA"


# ---------------------------------------------------------------- estado persistente

@pytest.fixture
def temp_db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'bot.db'}")
    database.Base.metadata.create_all(bind=eng)
    return tmp_path / "bot.db", sessionmaker(bind=eng)


def test_settings_roundtrip(temp_db):
    _, factory = temp_db
    assert database.load_setting("autotrading", False, session_factory=factory) is False
    assert database.save_setting("autotrading", True, session_factory=factory)
    assert database.load_setting("autotrading", False, session_factory=factory) is True
    database.save_setting("bot_mode", "SNIPER", session_factory=factory)
    assert database.load_setting("bot_mode", session_factory=factory) == "SNIPER"


def test_load_setting_falls_back_to_default_on_error():
    def broken():
        raise RuntimeError("sin base de datos")
    assert database.load_setting("autotrading", False, session_factory=broken) is False


def test_vigilante_disables_autotrading_in_the_motor_table(temp_db):
    path, factory = temp_db
    database.save_setting("autotrading", True, session_factory=factory)
    assert vigilante.disable_autotrading(path)
    assert database.load_setting("autotrading", True, session_factory=factory) is False


def test_toggle_endpoint_persists(monkeypatch):
    saved = {}
    monkeypatch.setattr(main, "save_setting", lambda k, v: saved.update({k: v}) or True)
    monkeypatch.setattr(main.kill_switch, "state", {"locked": False, "lock_reason": ""})
    monkeypatch.setattr(main, "auto_trading_enabled", False)
    client = TestClient(main.app)
    r = client.post("/bot/autotrading", json={"enabled": True}, headers={"origin": "http://localhost:5180"})
    assert r.status_code == 200 and r.json()["autotrading"] is True
    assert saved == {"autotrading": True}
    client.post("/bot/autotrading", json={"enabled": False}, headers={"origin": "http://localhost:5180"})
    assert saved == {"autotrading": False}


# ---------------------------------------------------------------- vigilante

def test_restart_policy_backs_off_and_gives_up():
    p = vigilante.RestartPolicy(max_per_hour=3, backoff=(5, 10, 20))
    t = 10_000.0
    assert p.delay(t) == 0
    delays = []
    for i in range(3):
        p.record(t + i)
        delays.append(p.delay(t + i))
        assert not p.should_give_up(t + i)
    assert delays == [5, 10, 20]
    p.record(t + 3)
    assert p.should_give_up(t + 3)


def test_restart_policy_forgets_after_an_hour():
    p = vigilante.RestartPolicy(max_per_hour=2)
    p.record(0)
    p.record(1)
    p.record(2)
    assert p.should_give_up(2)
    p.record(3700)
    assert p.recent(3700) == 1 and not p.should_give_up(3700)


def test_python_console_exe_prefers_python_over_pythonw(monkeypatch, tmp_path):
    pyw = tmp_path / "pythonw.exe"
    py = tmp_path / "python.exe"
    pyw.touch()
    py.touch()
    monkeypatch.setattr(vigilante.sys, "executable", str(pyw))
    assert vigilante.python_console_exe() == str(py)


def test_heartbeat_age_is_fresh_after_write(tmp_path):
    path = tmp_path / "latido.json"
    start = time.time()
    bot_runtime.write_heartbeat(path, mt5_connected=False)
    assert bot_runtime.heartbeat_overdue(bot_runtime.read_heartbeat(path), start - 1, time.time(), 180, 120) < 0


# ---------------------------------------------------------------- revisión del 15-dic-2026

def test_down_watcher_waits_alerts_repeats_and_reports_recovery():
    w = bot_runtime.DownWatcher(grace=600, repeat=3600)
    assert w.update(False, 0) is None                 # recién caído: puede ser un reinicio de MetaTrader
    assert w.update(False, 599) is None
    assert w.update(False, 600) == "caido"
    assert w.update(False, 1200) is None              # no se repite enseguida
    assert w.update(False, 4200) == "caido"           # sí cada `repeat`
    assert w.update(True, 4300) == "recuperado" and w.down_since is None
    assert w.update(True, 4400) is None


def test_down_watcher_short_blip_never_alerts():
    w = bot_runtime.DownWatcher(grace=600)
    assert w.update(False, 0) is None and w.update(True, 60) is None and w.update(False, 100) is None


def test_suspend_gap_detects_a_sleeping_pc():
    assert bot_runtime.suspend_gap(1000, None, 20) == 0
    assert bot_runtime.suspend_gap(1005, 1000, 20) == 0            # bucle normal de 5 s
    assert bot_runtime.suspend_gap(1000 + 18_768, 1000, 20) == 18_768   # el hueco real de 5,2 h del 15-dic


def test_server_offset_needs_fresh_ticks_from_two_symbols():
    now = 1_800_000_000.0
    fresh = lambda h, age=3: now + h * 3600 - age
    assert bot_runtime.estimate_server_offset_hours([fresh(2), fresh(2, 1), fresh(2, 40)], now, previous=9) == 2
    assert bot_runtime.estimate_server_offset_hours([fresh(3), fresh(3)], now) == 3             # horario de verano
    assert bot_runtime.estimate_server_offset_hours([fresh(2)], now, previous=2) == 2           # un solo voto: se conserva
    stale = [now + 2 * 3600 - 7 * 3600 - 1234, now + 2 * 3600 - 49 * 3600 - 777]               # mercado cerrado
    assert bot_runtime.estimate_server_offset_hours(stale, now, previous=2) == 2
    assert bot_runtime.estimate_server_offset_hours([], now) is None


def test_server_epoch_to_utc_matches_the_real_trades_of_14_dec():
    """El 14-dic el cierre de la pata TP1 de USDJPY salió a las 16:34 en la bitácora, antes de abrirse (17:53 UTC)."""
    from datetime import datetime
    # MT5 entrega 21:34:00 «del servidor» (UTC+2) como epoch; en UTC real son las 19:34:00
    epoch = datetime(2026, 12, 14, 21, 34, 0).replace(tzinfo=__import__("datetime").timezone.utc).timestamp()
    assert bot_runtime.server_epoch_to_utc(epoch, 2) == datetime(2026, 12, 14, 19, 34, 0)
    assert bot_runtime.server_epoch_to_utc(epoch, 2) > datetime(2026, 12, 14, 17, 53, 59)


def test_vigilante_does_not_restart_during_the_resume_grace(monkeypatch):
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vigilante.py"),
               encoding="utf-8").read()
    assert "suspend_gap" in src and "resume_grace_until" in src and "elif overdue > 0 and now >= resume_grace_until" in src
    assert vigilante.RESUME_GRACE_SECONDS >= 60 and vigilante.SUSPEND_GAP_SECONDS > vigilante.CHECK_EVERY_SECONDS
