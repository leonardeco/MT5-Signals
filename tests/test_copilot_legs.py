import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import quant_bot_copilot  # noqa: E402
from quant_bot_copilot import QuantBotCopilot  # noqa: E402


class FakeMT5:
    POSITION_TYPE_BUY, TRADE_ACTION_SLTP, TRADE_RETCODE_DONE, TIMEFRAME_M15 = 0, 6, 10009, 15

    def __init__(self, positions):
        self.positions, self.sent = positions, []

    def positions_get(self, magic=None):
        return self.positions

    def symbol_info(self, s):
        return SimpleNamespace(digits=5, point=0.00001, volume_min=0.01, volume_step=0.01)

    def symbol_info_tick(self, s):
        return SimpleNamespace(bid=1.1050, ask=1.1051)

    def copy_rates_from_pos(self, *a):
        return None

    def order_send(self, req):
        self.sent.append(req)
        return SimpleNamespace(retcode=self.TRADE_RETCODE_DONE)


def pos(ticket, current, sl=1.0950):
    return SimpleNamespace(ticket=ticket, type=0, symbol="EURUSD", volume=0.1, price_open=1.1000,
                           price_current=current, sl=sl, tp=1.1200)


def run(monkeypatch, positions, meta):
    fake = FakeMT5(positions)
    monkeypatch.setattr(quant_bot_copilot, "mt5", fake)
    QuantBotCopilot().manage_smart_trailing_and_partials(7, None, meta)
    return fake.sent


META = {556: {"leg": "TP2", "group_id": 555}, 555: {"leg": "TP1", "group_id": 555}}


def test_tp2_leg_moves_to_breakeven_once_tp1_leg_closed(monkeypatch):
    sent = run(monkeypatch, [pos(556, 1.1060)], META)
    assert len(sent) == 1 and sent[0]["position"] == 556 and sent[0]["sl"] == 1.1


def test_tp2_leg_waits_while_tp1_leg_is_open(monkeypatch):
    assert run(monkeypatch, [pos(555, 1.1060), pos(556, 1.1060)], META) == []


def test_tp2_leg_not_moved_if_losing_or_already_at_breakeven(monkeypatch):
    assert run(monkeypatch, [pos(556, 1.0990)], META) == []
    assert run(monkeypatch, [pos(556, 1.1060, sl=1.1000)], META) == []


def test_single_min_lot_moves_to_breakeven_at_tp1_without_partial(monkeypatch):
    # Orden única de lote mínimo: no hay mitad que cerrar, pero al tocar TP1 el stop pasa a breakeven
    p = SimpleNamespace(ticket=900, type=0, symbol="EURUSD", volume=0.01, price_open=1.1000,
                        price_current=1.1050, sl=1.0950, tp=1.1200)
    sent = run(monkeypatch, [p], {900: {"leg": "UNICA", "tp1": 1.1040, "volume_initial": 0.01, "risk": 0.005}})
    assert len(sent) == 1 and sent[0]["action"] == FakeMT5.TRADE_ACTION_SLTP and sent[0]["sl"] == 1.1


def test_single_min_lot_keeps_stop_before_tp1(monkeypatch):
    p = SimpleNamespace(ticket=901, type=0, symbol="EURUSD", volume=0.01, price_open=1.1000,
                        price_current=1.1030, sl=1.0950, tp=1.1200)
    assert run(monkeypatch, [p], {901: {"leg": "UNICA", "tp1": 1.1060, "volume_initial": 0.01}}) == []


def test_default_mode_is_paridad_55_and_legacy_institutional_migrates_once():
    import main
    cop = QuantBotCopilot()
    assert cop.mode == "PARIDAD"
    sig55 = cop.enrich_signal_with_bot_telemetry(
        {"symbol": "EURUSD", "direction": "BUY", "score": 55, "reasons": [], "pillars": {"smc_liquidity": 0}}, None
    )
    assert sig55["bot_approved"] is True
    cop.set_mode("INSTITUTIONAL")
    sig60 = cop.enrich_signal_with_bot_telemetry(
        {"symbol": "EURUSD", "direction": "BUY", "score": 60, "reasons": [], "pillars": {"smc_liquidity": 0}}, None
    )
    assert sig60["bot_approved"] is False

    assert main.resolve_startup_mode(None, False) == ("PARIDAD", True)
    assert main.resolve_startup_mode("INSTITUTIONAL", False) == ("PARIDAD", True)
    assert main.resolve_startup_mode("SNIPER", False) == ("SNIPER", True)
    assert main.resolve_startup_mode("INSTITUTIONAL", True) == ("INSTITUTIONAL", False)


def test_motor_legs_close_by_time_at_8_hours_and_hb_is_never_touched(monkeypatch):
    t_open = 1_700_000_000
    p_before = SimpleNamespace(ticket=701, type=0, symbol="EURUSD", volume=0.05, price_open=1.1000,
                               price_current=1.1010, sl=1.0950, tp=1.1200, time=t_open)
    p_due_tp1 = SimpleNamespace(ticket=702, type=0, symbol="EURUSD", volume=0.05, price_open=1.1000,
                                price_current=1.1010, sl=1.0950, tp=1.1050, time=t_open)
    p_hb = SimpleNamespace(ticket=703, type=0, symbol="EURUSD", volume=0.10, price_open=1.1000,
                           price_current=1.1010, sl=1.0500, tp=0.0, time=t_open - 10 * 86400, comment="H-B 2026-12-01")

    fake = FakeMT5([p_before])
    fake.symbol_info_tick = lambda s: SimpleNamespace(bid=1.1010, ask=1.1011, time=t_open + quant_bot_copilot.MAX_HOLD_SECONDS - 1)
    monkeypatch.setattr(quant_bot_copilot, "mt5", fake)
    closed = []
    res = QuantBotCopilot().manage_smart_trailing_and_partials(
        7, None, {701: {"leg": "TP2", "group_id": 700}}, close_fn=lambda p, c: (closed.append(p.ticket) or True, None)
    )
    assert res == [] and closed == []

    fake_due = FakeMT5([p_due_tp1, p_hb])
    fake_due.symbol_info_tick = lambda s: SimpleNamespace(bid=1.1010, ask=1.1011, time=t_open + quant_bot_copilot.MAX_HOLD_SECONDS)
    monkeypatch.setattr(quant_bot_copilot, "mt5", fake_due)
    res_due = QuantBotCopilot().manage_smart_trailing_and_partials(
        7, None, {702: {"leg": "TP1", "group_id": 702}, 703: {"leg": "HB"}},
        close_fn=lambda p, c: (closed.append((p.ticket, c)) or SimpleNamespace(price=1.1010), None),
    )
    assert res_due == [(702, "EURUSD")]
    assert closed == [(702, "Bot Cierre 8h TIEMPO")]
