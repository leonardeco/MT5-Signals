"""Fase 3 del plan: EA Guardián. La lógica espejo en Python y su paridad con mql5/GuardianSenales.mq5."""
import json
import os
import re
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import guardian  # noqa: E402
import main  # noqa: E402
import execution  # noqa: E402
from guardian import BUY, SELL  # noqa: E402

EA = (Path(__file__).resolve().parents[1] / "mql5" / "GuardianSenales.mq5").read_text(encoding="utf-8")


def pos(ticket, comment, type_=BUY, open_=1.1000, current=1.1010, sl=1.0950, time=1000, symbol="EURUSD",
        magic=guardian.MAGIC_NUMBER):
    return {"ticket": ticket, "symbol": symbol, "type": type_, "comment": comment, "time": time,
            "price_open": open_, "price_current": current, "sl": sl, "magic": magic}


# ---------------------------------------------------------------- paridad con el .mq5

def ea_input(name):
    m = re.search(rf"input\s+\w+\s+{name}\s*=\s*([^;]+);", EA)
    assert m, name
    return m.group(1).strip()


def ea_const(name):
    m = re.search(rf'const string {name}\s*=\s*"([^"]*)"', EA)
    assert m, name
    return m.group(1)


def test_ea_defaults_match_python_and_motor():
    assert int(ea_input("InpMagic")) == guardian.MAGIC_NUMBER == main.MAGIC_NUMBER
    assert float(ea_input("InpMaxDailyLossPct")) == guardian.MAX_DAILY_LOSS_PCT == main.kill_switch.max_daily_loss_pct
    assert int(ea_input("InpSiblingWindowSec")) == guardian.SIBLING_WINDOW_SECONDS
    assert int(ea_input("InpHeartbeatMinutes")) == guardian.HEARTBEAT_STALE_MINUTES
    assert ea_input("InpSinLatido") == "SIN_LATIDO_AVISAR"  # por defecto no altera ninguna operación


def test_ea_file_names_and_leg_suffixes_match():
    assert ea_const("HB_FILE") == guardian.HEARTBEAT_NAME
    assert ea_const("STATUS_FILE") == guardian.STATUS_NAME
    assert ea_const("RESET_FILE") == guardian.RESET_NAME
    assert ea_const("TP1_SUFFIX") == guardian.TP1_SUFFIX
    assert ea_const("TP2_SUFFIX") == guardian.TP2_SUFFIX


def test_leg_comments_from_execution_end_with_the_suffixes(monkeypatch):
    """Las patas se reconocen por el comentario: execution debe seguir generándolo así y sin cortarlo."""
    sent = []

    def fake_market(broker, direction, volume, sl, tp, magic, comment):
        sent.append(comment)
        return SimpleNamespace(order=len(sent), price=1.1), None, volume
    monkeypatch.setattr(execution, "send_market_order", fake_market)
    monkeypatch.setattr(execution.mt5, "symbol_info", lambda s: SimpleNamespace(volume_min=0.01, volume_step=0.01))
    for base in ("QuantBot 100", "QuantApp Signal"):
        sent.clear()
        execution.send_plan_orders("EURUSD", "BUY", 0.2, 1.09, 1.105, 1.12, guardian.MAGIC_NUMBER, base)
        assert sent[0].endswith(guardian.TP1_SUFFIX) and sent[1].endswith(guardian.TP2_SUFFIX)
        assert all(len(c) <= 31 for c in sent)  # MT5 corta el comentario a 31 caracteres


def test_ea_never_opens_trades():
    for forbidden in ("Buy(", "Sell(", "PositionOpen", "OrderOpen", "TRADE_ACTION_DEAL", "OrderSend"):
        assert forbidden not in EA, forbidden


def test_ea_only_touches_its_magic():
    # cada bucle sobre posiciones filtra por el magic antes de actuar
    loops = EA.count("for(int i = PositionsTotal() - 1; i >= 0; i--)")
    assert loops == EA.count("PositionGetInteger(POSITION_MAGIC) != InpMagic") - 1  # el -1: Tp1SiblingOpen


# ---------------------------------------------------------------- breakeven de la pata TP2

def test_tp2_waits_while_tp1_is_open():
    tp1, tp2 = pos(1, "QuantBot 80 TP1"), pos(2, "QuantBot 80 TP2", time=1001)
    assert not guardian.tp2_needs_breakeven(tp2, [tp1, tp2])


def test_tp2_goes_to_breakeven_when_tp1_closed_and_in_profit():
    tp2 = pos(2, "QuantBot 80 TP2")
    assert guardian.tp2_needs_breakeven(tp2, [tp2])


@pytest.mark.parametrize("p", [
    pos(2, "QuantBot 80 TP2", current=1.0990),                        # en pérdida
    pos(2, "QuantBot 80 TP2", sl=1.1000),                             # ya en breakeven
    pos(2, "QuantBot 80 TP2", magic=999),                             # no es del bot
    pos(2, "QuantBot 80 UNICA"),                                      # no es una pata TP2
    pos(2, "QuantBot 80 TP2", type_=SELL, open_=1.1, current=1.101),  # venta en pérdida
])
def test_tp2_no_breakeven_cases(p):
    assert not guardian.tp2_needs_breakeven(p, [p])


def test_sell_leg_breakeven():
    tp2 = pos(2, "QuantBot 80 TP2", type_=SELL, open_=1.1000, current=1.0980, sl=1.1050)
    assert guardian.tp2_needs_breakeven(tp2, [tp2])
    tp2["sl"] = 1.1000
    assert not guardian.tp2_needs_breakeven(tp2, [tp2])


def test_tp1_of_another_plan_does_not_block():
    """Otro plan en el mismo símbolo, abierto mucho antes o en el otro sentido, no cuenta como su pata TP1."""
    tp2 = pos(2, "QuantBot 80 TP2", time=10_000)
    old_tp1 = pos(1, "QuantBot 70 TP1", time=10_000 - 3600)
    other_side = pos(3, "QuantBot 70 TP1", type_=SELL, time=10_000)
    other_symbol = pos(4, "QuantBot 70 TP1", symbol="GBPUSD", time=10_000)
    assert guardian.tp2_needs_breakeven(tp2, [tp2, old_tp1, other_side, other_symbol])


# ---------------------------------------------------------------- kill switch y latido

@pytest.mark.parametrize("start,equity,hit", [(100_000, 97_000, True), (100_000, 97_001, False),
                                              (100_000, 105_000, False), (0, 50, False)])
def test_kill_switch(start, equity, hit):
    assert guardian.kill_switch_hit(start, equity) is hit


def test_heartbeat_stale():
    assert not guardian.heartbeat_stale(None, 10_000)      # sin archivo: no se actúa
    assert not guardian.heartbeat_stale(10_000 - 600, 10_000)
    assert guardian.heartbeat_stale(10_000 - 601, 10_000)


def test_stale_protect_only_in_profit():
    assert guardian.stale_protect_needed(pos(1, "QuantBot 80 TP1"))
    assert not guardian.stale_protect_needed(pos(1, "QuantBot 80 TP1", current=1.0990))
    assert not guardian.stale_protect_needed(pos(1, "x", magic=1))


# ---------------------------------------------------------------- archivos compartidos

def test_common_files_dir():
    assert guardian.common_files_dir(SimpleNamespace(commondata_path=r"C:\x\Common")) == Path(r"C:\x\Common") / "Files"
    assert guardian.common_files_dir(None) is None


def test_heartbeat_file_is_plain_unix_seconds(tmp_path):
    assert guardian.write_heartbeat(tmp_path, now=1796887745.9)
    assert (tmp_path / guardian.HEARTBEAT_NAME).read_text(encoding="ascii") == "1796887745"
    assert not guardian.write_heartbeat(None)


def test_read_status_alive_locked_and_stale(tmp_path):
    f = tmp_path / guardian.STATUS_NAME
    assert guardian.read_status(tmp_path, now=1000)["installed"] is False
    f.write_text(json.dumps({"ts": 990, "lock": 1, "ultima_accion": "KILL SWITCH"}), encoding="ascii")
    st = guardian.read_status(tmp_path, now=1000)
    assert st == {"installed": True, "alive": True, "locked": True, "age_seconds": 10, "last_action": "KILL SWITCH"}
    assert guardian.read_status(tmp_path, now=1031)["alive"] is False


def test_read_status_survives_utf16_and_garbage(tmp_path):
    f = tmp_path / guardian.STATUS_NAME
    f.write_text(json.dumps({"ts": 1000, "lock": 0}), encoding="utf-16")
    assert guardian.read_status(tmp_path, now=1000)["alive"]
    f.write_bytes(b"{a medias")
    assert guardian.read_status(tmp_path, now=1000) == {"installed": True, "alive": False, "locked": False,
                                                        "age_seconds": None, "last_action": ""}


def test_reset_request_carries_local_date(tmp_path):
    assert guardian.request_reset(tmp_path, today=date(2026, 12, 10))
    assert (tmp_path / guardian.RESET_NAME).read_text(encoding="ascii") == "20261210"


def test_risk_reset_endpoint_also_resets_the_guardian(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(main, "_common_files_dir", tmp_path)
    monkeypatch.setattr(main.kill_switch, "reset_lock", lambda: {"status": "unlocked"})
    r = TestClient(main.app).post("/risk/reset", headers={"origin": "http://localhost:5180"})
    assert r.status_code == 200
    assert (tmp_path / guardian.RESET_NAME).read_text(encoding="ascii") == date.today().strftime("%Y%m%d")


def test_motor_alerts_on_telegram_when_the_guardian_stays_down(monkeypatch):
    import bot_runtime
    sent = []
    monkeypatch.setattr(main, "notifier", SimpleNamespace(notify=lambda t, key=None: sent.append(t) or True, enabled=True))
    monkeypatch.setattr(main, "guardian_watch", bot_runtime.DownWatcher(grace=600, repeat=3600))
    monkeypatch.setattr(main, "update_server_offset", lambda now: None)
    monkeypatch.setattr(main, "_account_checked_at", 0.0)
    status = {"alive": False, "locked": False}
    monkeypatch.setattr(main.guardian, "read_status", lambda d, now: dict(status))
    monkeypatch.setattr(main.mt5, "account_info", lambda: None)
    monkeypatch.setattr(main.mt5, "terminal_info", lambda: None)
    clock = {"t": 10_000.0}
    monkeypatch.setattr(main.time, "time", lambda: clock["t"])
    main.refresh_account_state(force=True)
    assert sent == []                                       # recién caído
    clock["t"] += 601
    main.refresh_account_state(force=True)
    assert len(sent) == 1 and "EA Guardián lleva" in sent[0] and "arrastra GuardianSenales" in sent[0]
    status["alive"] = True
    clock["t"] += 60
    main.refresh_account_state(force=True)
    assert "vuelve a estar activo" in sent[-1]
