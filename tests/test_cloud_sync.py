"""Fase 8: copia en la nube (motor → /api/sync, web → pausar/reanudar)."""
import io
import json
import os
import sys
from datetime import datetime
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import alertas  # noqa: E402
import cloud_sync as C  # noqa: E402

TOKEN = "clave-del-motor-de-prueba-1234567890"


class FakeServer:
    """Hace de Vercel: guarda las peticiones y responde lo que se le programe."""

    def __init__(self, command=None, fail=False):
        self.requests = []
        self.command = command
        self.fail = fail

    def __call__(self, req, timeout=15):
        body = json.loads(req.data.decode()) if req.data else None
        self.requests.append((req.get_method(), req.full_url, req.get_header("Authorization"), body))
        if self.fail:
            raise OSError(f"sin red llamando a {req.full_url} con {req.get_header('Authorization')}")
        if req.get_method() == "GET" and req.full_url.endswith("/api/command"):
            status, payload = (200, self.command) if self.command else (204, None)
        elif req.get_method() == "DELETE":
            status, payload = 204, None
        else:
            status, payload = 200, {"ok": True}
        raw = json.dumps(payload).encode() if payload is not None else b""

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        r = Resp(raw)
        r.status = status
        return r


class Clock:
    def __init__(self, t=10_000.0):
        self.t = t

    def __call__(self):
        return self.t


def make(server, clock=None):
    return C.CloudSync(TOKEN, base="https://ejemplo.test", opener=server, clock=clock or Clock())


MARKET = {
    "mt5_connected": True, "autotrading": True, "paused": False,
    "account": {"balance": 100000, "equity": 99990, "profit": -10, "free_margin": 99000, "margin": 990},
    "risk": {"daily_pnl_pct": -0.01, "max_daily_loss_pct": 3.0, "locked": False, "lock_reason": "",
             "starting_balance": 100000},
    "account_check": {"login": 116947655, "demo": True, "hedging": True, "algo_trading": True,
                      "guardian": {"alive": True, "last_action": "x"}, "warnings": ["w"]},
    "verdict": {"headline": "Sin entrada"},
    "positions": [{"symbol": "EURUSD", "type": "BUY", "volume": 0.1, "price_open": 1.1, "price_current": 1.101,
                   "sl": 1.09, "tp": 1.12, "profit": 10.0, "is_breakeven": False, "ticket": 5}],
    "signals": [{"symbol": "EURUSD", "direction": "BUY", "state": "ACTIVADA", "score": 80, "reasons": ["…"]}],
}


def test_status_payload_is_a_safe_subset():
    st = C.status_payload(MARKET, {"MOTOR": {"name": "Motor", "stage": "ENSAYO_DEMO", "can_send": True,
                                             "send_reason": "demo", "live": {"n": 0}, "expected_r": -0.04,
                                             "reason": "interno"}}, now=0)
    assert st["cuenta"] == {"login": 116947655, "demo": True, "hedging": True, "algo_trading": True}
    assert st["guardian"] is True and st["verdict"] == "Sin entrada" and st["ts"].startswith("1970-01-01")
    assert "ticket" not in st["positions"][0] and "reasons" not in st["signals"][0]
    assert "reason" not in st["strategies"]["MOTOR"] and st["strategies"]["MOTOR"]["stage"] == "ENSAYO_DEMO"


def test_trade_payload_marks_naive_times_as_utc():
    t = SimpleNamespace(ticket=1, symbol="EURUSD", direction="BUY", strategy=None, leg="TP1", group_id=1,
                        volume_initial=0.1, entry_price=1.1, close_price=None, sl_initial=1.09, tp_initial=1.105,
                        status="OPEN", profit=0.0, r_multiple=None, open_time=datetime(2026, 12, 10, 18, 0),
                        close_time=None)
    p = C.trade_payload(t)
    assert p["strategy"] == "MOTOR" and p["open_time"] == "2026-12-10T18:00:00+00:00" and p["close_time"] is None


def test_sync_due_only_when_something_changed_or_heartbeat():
    clock = Clock()
    s = make(FakeServer(), clock)
    assert s.sync_due()                                  # al arrancar: hay que enviar el estado
    s.dirty, s.last_sync = False, clock.t
    clock.t += 60
    assert not s.sync_due()                              # nada cambió: Neon puede dormir
    s.record_event("orden enviada")
    assert s.sync_due()                                  # un aviso: se envía (con 30 s de margen)
    s.dirty = False
    clock.t = s.last_sync + C.HEARTBEAT_SECONDS
    assert s.sync_due()                                  # pulso cada 15 min
    assert not C.CloudSync("", opener=FakeServer()).sync_due()


def test_send_uses_motor_key_and_clears_only_confirmed_events():
    server = FakeServer()
    s = make(server)
    s.record_event("🚀 Orden BUY EURUSD")
    assert s.send(lambda: {"status": {"x": 1}, "trades": []})
    method, url, auth, body = server.requests[0]
    assert (method, url, auth) == ("POST", "https://ejemplo.test/api/sync", f"Bearer {TOKEN}")
    assert body["events"][0]["text"] == "🚀 Orden BUY EURUSD" and len(s.events) == 0 and not s.dirty


def test_failed_send_keeps_events_and_hides_the_key():
    s = make(FakeServer(fail=True))
    s.record_event("aviso")
    assert not s.send(lambda: {"status": {}})
    assert len(s.events) == 1 and s.dirty
    assert TOKEN not in s.last_error and "<CLAVE>" in s.last_error


def test_web_can_only_pause_or_resume():
    applied = []
    server = FakeServer(command={"id": 42, "action": "pausar"})
    s = make(server)
    assert s.poll_command(lambda a: applied.append(a) or "ok") == "ok"
    assert applied == ["pausar"]
    assert server.requests[-1][:2] == ("DELETE", "https://ejemplo.test/api/command?id=42")
    for bad in ({"id": 1, "action": "comprar"}, {"id": 2, "action": "cerrar"}):
        assert make(FakeServer(command=bad)).poll_command(lambda a: applied.append(a)) is None
    assert applied == ["pausar"]
    assert make(FakeServer()).poll_command(lambda a: applied.append(a)) is None   # 204: nada pendiente


def test_notifier_feeds_the_cloud_history():
    s = make(FakeServer())
    n = alertas.Notifier(None)
    n.listener = s.record_event
    n.notify("⏸️ Bot EN PAUSA (web)")
    assert s.events[-1]["text"] == "⏸️ Bot EN PAUSA (web)"
    n.listener = lambda t: 1 / 0
    assert n.notify("otro aviso") is True     # un oyente roto no impide avisar


# ---------------------------------------------------------------- curva de equidad

def test_equity_samples_roundtrip_and_dedupe(tmp_path):
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    import database
    eng = create_engine(f"sqlite:///{tmp_path / 'e.db'}")
    database.Base.metadata.create_all(bind=eng)
    factory = sessionmaker(bind=eng)
    now = datetime.now(timezone.utc)
    for i, eq in enumerate((100000.0, 100050.5, 99980.25)):
        assert database.add_equity_sample(100000.0, eq, now - timedelta(minutes=10 - 5 * i), factory)
    assert database.add_equity_sample(100000.0, 1.0, now - timedelta(minutes=10), factory)   # mismo instante: se ignora
    old = database.add_equity_sample(100000.0, 5.0, now - timedelta(hours=50), factory)
    series = database.recent_equity(36, factory)
    assert old and [p["equity"] for p in series] == [100000.0, 100050.5, 99980.25]    # 50 h atrás queda fuera
    assert series[0]["ts"].endswith("+00:00") and series[0]["ts"] < series[-1]["ts"]


def test_sample_equity_every_five_minutes_and_only_with_real_data(monkeypatch):
    import main
    saved = []
    monkeypatch.setattr(main, "add_equity_sample", lambda b, e: saved.append((b, e)) or True)
    monkeypatch.setattr(main, "_last_equity_sample", 0.0)
    live = {"mt5_connected": True, "account": {"balance": 100000.0, "equity": 100020.5}}
    monkeypatch.setattr(main, "latest_market", {**live, "mt5_connected": False})
    assert not main.sample_equity(1_000.0)                      # sin MT5 no hay datos reales
    monkeypatch.setattr(main, "latest_market", {**live, "account": {}})
    assert not main.sample_equity(1_000.0)                      # cuenta vacía (arranque): no se guarda un 0
    monkeypatch.setattr(main, "latest_market", live)
    assert main.sample_equity(1_000.0) and saved == [(100000.0, 100020.5)]
    assert not main.sample_equity(1_000.0 + main.EQUITY_SAMPLE_SECONDS - 1)
    assert main.sample_equity(1_000.0 + main.EQUITY_SAMPLE_SECONDS) and len(saved) == 2


def test_cloud_payload_carries_the_equity_series(monkeypatch, tmp_path):
    import main
    import database
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    # Bitácora temporal: el payload lee trade_records y en GitHub no existe quant_terminal.db (regresión del 15-dic)
    eng = create_engine(f"sqlite:///{tmp_path / 'payload.db'}")
    database.Base.metadata.create_all(bind=eng)
    monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=eng))
    monkeypatch.setattr(main, "recent_equity", lambda hours: [{"ts": "2026-12-10T18:00:00+00:00", "balance": 1.0, "equity": 2.0}])
    monkeypatch.setattr(main, "latest_market", {"strategies": {}})
    payload = main.build_cloud_payload()
    assert payload["equity"] == [{"ts": "2026-12-10T18:00:00+00:00", "balance": 1.0, "equity": 2.0}]
