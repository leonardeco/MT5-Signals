"""Fase 2 del plan: avisos y control por Telegram (solo lectura más pausa)."""
import os
import sys
import urllib.request
from datetime import datetime
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import alertas  # noqa: E402
import main  # noqa: E402

CHAT = "12345"


# ---------------------------------------------------------------- comandos

@pytest.mark.parametrize("text,expected", [
    ("/estado", "estado"),
    ("/Estado@mt5_bot", "estado"),
    ("/posiciones ahora", "posiciones"),
    ("/pausar", "pausar"),
    ("/reanudar", "reanudar"),
    ("/start", "ayuda"),
    ("/help", "ayuda"),
    ("/comprar EURUSD", None),   # no existe ningún comando para operar
    ("/cerrar 123", None),
    ("estado", None),
    ("/", None),
    ("", None),
    (None, None),
])
def test_parse_command(text, expected):
    assert alertas.parse_command(text) == expected


def update(text, chat=CHAT, uid=1):
    return {"update_id": uid, "message": {"chat": {"id": int(chat)}, "text": text}}


class FakeClient:
    def __init__(self, batches=None):
        self.batches = list(batches or [])
        self.calls = []
        self.sent = []

    def get_updates(self, offset, timeout=25):
        self.calls.append((offset, timeout))
        return self.batches.pop(0) if self.batches else []

    def send_message(self, chat_id, text):
        self.sent.append((chat_id, text))
        return True


def poller(handlers=None, client=None):
    calls = []
    hs = handlers or {
        "estado": lambda: calls.append("estado") or "ok estado",
        "posiciones": lambda: "ok posiciones",
        "pausar": lambda: calls.append("pausar") or "pausado",
        "reanudar": lambda: calls.append("reanudar") or "reanudado",
    }
    return alertas.CommandPoller(client or FakeClient(), CHAT, hs), calls


def test_commands_from_other_chats_are_ignored():
    p, calls = poller()
    assert p.handle(update("/pausar", chat="999")) is None
    assert calls == []


def test_authorized_command_runs_its_handler():
    p, calls = poller()
    assert p.handle(update("/pausar")) == "pausado" and calls == ["pausar"]
    assert "No se abren ni se cierran" not in p.handle(update("/estado"))
    assert "Desde aquí no se abren ni se cierran operaciones" in p.handle(update("/ayuda"))


def test_plain_text_and_unknown_commands_get_no_answer():
    p, calls = poller()
    assert p.handle(update("hola")) is None
    assert p.handle(update("/comprar EURUSD")) is None
    assert calls == []


def test_failing_handler_answers_without_raising():
    p, _ = poller({"estado": lambda: 1 / 0, "posiciones": str, "pausar": str, "reanudar": str})
    assert "No se pudo" in p.handle(update("/estado"))


def test_poll_once_replies_and_advances_offset():
    client = FakeClient([[update("/estado", uid=7), update("/pausar", chat="999", uid=8)]])
    p, calls = poller(client=client)
    assert p.poll_once() == 2
    assert p.offset == 9
    assert client.sent == [(CHAT, "ok estado")]   # al chat ajeno no se le responde
    assert calls == ["estado"]


def test_old_messages_are_skipped_on_start():
    """Un /pausar de ayer no debe aplicarse al arrancar hoy."""
    client = FakeClient([[update("/pausar", uid=41)]])
    p, calls = poller(client=client)
    p.skip_pending()
    assert p.offset == 42 and calls == []
    assert client.calls[0] == (-1, 0)


# ---------------------------------------------------------------- avisos

class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def test_notifier_antispam_by_key():
    sent = []
    clock = Clock()
    n = alertas.Notifier(lambda m: sent.append(m) or True, cooldown=900, clock=clock)
    assert n.send_now("caída", key="caida")
    assert not n.send_now("caída otra vez", key="caida")
    clock.t += 901
    assert n.send_now("caída de nuevo", key="caida")
    assert n.send_now("sin clave siempre sale") and n.send_now("sin clave siempre sale")
    assert len(sent) == 4 and all(m.startswith("📈 MT5 Señales") for m in sent)


def test_notifier_without_telegram_only_logs():
    n = alertas.Notifier(None)
    assert not n.enabled
    assert n.notify("solo log") is True
    assert n.send_now("solo log") is False


def test_failed_delivery_never_raises():
    def boom(_):
        raise RuntimeError("sin red")
    n = alertas.Notifier(boom)
    assert n.send_now("aviso") is False


def test_notify_is_queued_and_delivered_in_background():
    sent = []
    n = alertas.Notifier(lambda m: sent.append(m) or True)
    n.notify("orden enviada")
    n.flush(timeout=5)
    for _ in range(50):
        if sent:
            break
        __import__("time").sleep(0.05)
    assert sent and "orden enviada" in sent[0]


def test_notifier_from_env_needs_token_and_chat():
    assert not alertas.notifier_from_env(environ={"TELEGRAM_BOT_TOKEN": "x"}).enabled
    assert alertas.notifier_from_env(environ={"TELEGRAM_BOT_TOKEN": "x", "TELEGRAM_CHAT_ID": "1"}).enabled


def test_token_never_appears_in_errors(monkeypatch):
    token = "123456:SECRETO-del-bot"

    def fail(req, timeout=10):
        raise OSError(f"fallo al abrir {req.full_url}")
    monkeypatch.setattr(urllib.request, "urlopen", fail)
    with pytest.raises(RuntimeError) as exc:
        alertas.TelegramClient(token).send_message(CHAT, "hola")
    assert token not in str(exc.value) and "<TOKEN>" in str(exc.value)


# ---------------------------------------------------------------- textos y resumen

MARKET = {
    "mt5_connected": True,
    "account": {"balance": 100000, "equity": 99850.5, "profit": -149.5},
    "risk": {"daily_pnl_pct": -0.15, "max_daily_loss_pct": 3.0, "locked": False},
    "account_check": {"known": True, "login": 116947655, "demo": True, "warnings": ["«Algo Trading» está apagado"]},
    "positions": [{"symbol": "EURUSD", "type": "BUY", "volume": 0.1, "price_open": 1.1, "sl": 1.09, "tp": 1.12,
                   "profit": -12.3, "is_breakeven": False}],
    "signals": [{"symbol": "GBPUSD", "direction": "SELL", "state": "ACTIVADA"}],
    "verdict": {"headline": "No operar: fuera de sesión"},
}


def test_format_status_has_the_essentials():
    text = alertas.format_status(MARKET, paused=True, autotrading=False)
    for piece in ("conectado", "116947655 (demo)", "99,850.50", "-0.15%", "apagado", "EN PAUSA",
                  "Posiciones abiertas: 1", "GBPUSD SELL", "Algo Trading", "No operar"):
        assert piece in text, piece


def test_format_status_before_first_scan():
    assert "aún no hay datos" in alertas.format_status({}, False, False)


def test_format_positions():
    assert alertas.format_positions({}) == "No hay posiciones abiertas."
    assert "EURUSD BUY 0.1 L" in alertas.format_positions(MARKET)


@pytest.mark.parametrize("hour,sent_on,due", [(7, None, False), (8, None, True), (9, "2026-12-10", False),
                                              (9, "2026-12-09", True)])
def test_summary_due(hour, sent_on, due):
    assert alertas.summary_due(datetime(2026, 12, 10, hour), sent_on, 8) is due


def test_daily_summary():
    fwd = {"MOTOR": {"n": 34, "avg_r": 0.282}, "H-B": {"n": 5, "avg_r": -0.217}, "reglas_modificadas": []}
    text = alertas.build_daily_summary(datetime(2026, 12, 10, 8), MARKET, False, False,
                                       {"n": 2, "r": 1.5}, {"n": 5, "r": -0.75}, fwd)
    assert "10/12/2026" in text and "+1.50R" in text and "-0.75R" in text
    assert "MOTOR n=34 +0.28R" in text and "H-B n=5 -0.22R" in text


# ---------------------------------------------------------------- integración con el motor

def test_signal_alerts_only_on_transition_to_activada():
    last = {}
    sig = {"symbol": "EURUSD", "direction": "BUY", "state": "EN_ZONA", "entry_price": 1.1, "sl": 1.09,
           "tp1": 1.105, "tp": 1.12, "auto_eligible": False}
    assert main.signal_alerts([sig], last) == []
    sig["state"] = "ACTIVADA"
    out = main.signal_alerts([sig], last)
    assert len(out) == 1 and "EURUSD BUY ACTIVADA" in out[0][0] and "SIN ventaja" in out[0][0]
    assert main.signal_alerts([sig], last) == []   # sigue activada: no se repite


def test_signal_alerts_silent_when_auto_operating_and_strict_in_manual_mode():
    demo_acc = {"known": True, "demo": True, "algo_trading": True}
    assert main.is_motor_auto_operating(True, False, False, "ENSAYO_DEMO", demo_acc, False)
    assert not main.is_motor_auto_operating(True, True, False, "ENSAYO_DEMO", demo_acc, False)

    # 1. Cuando el bot ya opera solo, no envía señales previas por Telegram (solo avisará al abrir la orden real)
    last_auto = {}
    clean = {"symbol": "EURUSD", "direction": "BUY", "state": "ACTIVADA", "entry_price": 1.1, "sl": 1.09,
             "tp1": 1.105, "tp": 1.12, "bot_approved": True, "lot_exceeds_risk": False,
             "origin_bar_close": 1000.0, "environment": {"allowed": True}}
    assert main.signal_alerts([clean], last_auto, auto_operating=True) == []

    # 2. En modo manual, descarta señales fuera de horario / con noticia / lote inválido, y no repite misma vela M15
    last_manual = {}
    outside_hours = {**clean, "environment": {"allowed": False}}
    assert main.signal_alerts([outside_hours], last_manual, auto_operating=False) == []

    last_manual.clear()
    out = main.signal_alerts([clean], last_manual, auto_operating=False)
    assert len(out) == 1
    # Si oscila a EN_ZONA y vuelve a ACTIVADA en la misma vela de origen (1000.0), no vuelve a molestar
    main.signal_alerts([{**clean, "state": "EN_ZONA"}], last_manual, auto_operating=False)
    assert main.signal_alerts([clean], last_manual, auto_operating=False) == []
    # En una vela M15 nueva (1900.0) sí avisa
    assert len(main.signal_alerts([{**clean, "origin_bar_close": 1900.0}], last_manual, auto_operating=False)) == 1


def test_pause_blocks_auto_trading_gate():
    ok_account = {"known": True, "algo_trading": True, "demo": True}
    assert main.auto_trade_gates_ok(ok_account, False, paused=False)
    assert not main.auto_trade_gates_ok(ok_account, False, paused=True)


def test_set_paused_persists_and_never_turns_autotrading_on(monkeypatch):
    saved = {}
    monkeypatch.setattr(main, "save_setting", lambda k, v: saved.update({k: v}) or True)
    monkeypatch.setattr(main, "auto_trading_enabled", False)
    assert "EN PAUSA" in main.set_paused(True, "Telegram") and main.bot_paused and saved == {"paused": True}
    msg = main.set_paused(False, "Telegram")
    assert not main.bot_paused and saved == {"paused": False}
    assert main.auto_trading_enabled is False and "sigue APAGADO" in msg


class FakeNotifier:
    def __init__(self):
        self.msgs = []

    def notify(self, text, key=None):
        self.msgs.append((text, key))
        return True


def test_open_plan_notifies_sent_orders_with_slippage(monkeypatch):
    fake = FakeNotifier()
    monkeypatch.setattr(main, "notifier", fake)
    monkeypatch.setattr(main, "account_state", {"hedging": True})
    r1 = SimpleNamespace(order=1, price=1.1002, request=SimpleNamespace(price=1.1000))
    r2 = SimpleNamespace(order=2, price=1.1002, request=SimpleNamespace(price=1.1000))
    monkeypatch.setattr(main, "send_plan_orders", lambda *a: ([(r1, 0.1, "TP1"), (r2, 0.1, "TP2")], None))
    db = SimpleNamespace(add=lambda r: None, commit=lambda: None)
    main.open_plan(db, "EURUSD", "EURUSD", "BUY", 0.2, 1.09, 1.105, 1.12, 80, "QuantBot 80")
    text = fake.msgs[0][0]
    assert "Orden BUY EURUSD" in text and "TP1 0.1 L @ 1.1002" in text and "desliz. +0.0002" in text


def test_open_plan_notifies_rejections(monkeypatch):
    fake = FakeNotifier()
    monkeypatch.setattr(main, "notifier", fake)
    monkeypatch.setattr(main, "send_plan_orders", lambda *a: ([], "AutoTrading disabled by client (10027)"))
    db = SimpleNamespace(add=lambda r: None, commit=lambda: None)
    main.open_plan(db, "EURUSD", "EURUSD", "BUY", 0.2, 1.09, 1.105, 1.12, 80, "QuantBot 80")
    assert fake.msgs == [("⛔ Orden BUY EURUSD rechazada: AutoTrading disabled by client (10027)",
                          "orden_rechazada_EURUSD")]


# ---------------------------------------------------------------- fase 5: prueba a futuro semanal

@pytest.mark.parametrize("now,last,due", [
    (datetime(2026, 12, 10, 9), None, False),                        # jueves: nunca entre semana
    (datetime(2026, 12, 12, 9), None, True),                         # sábado sin cálculo previo
    (datetime(2026, 12, 12, 9), "2026-12-10T08:00:00+00:00", False), # hace 2 días: espera
    (datetime(2026, 12, 19, 9), "2026-12-12T14:00:00+00:00", True),  # sábado siguiente
    (datetime(2026, 12, 13, 9), "basura", True),
])
def test_weekly_forward_due(now, last, due):
    assert alertas.weekly_forward_due(now, last) is due


def test_forward_report_text():
    res = {"congelado": "2026-10-15T08:10:38+00:00", "reglas_modificadas": [],
           "MOTOR": {"n": 34, "avg_r": 0.282, "t_stat": 1.28, "ic95_media": [-0.15, 0.71], "esperado_r": -0.04},
           "H-B": {"n": 5, "avg_r": -0.217, "t_stat": -0.32, "ic95_media": None, "esperado_r": 0.067}}
    text = alertas.build_forward_report(res)
    assert "2026-10-15" in text and "MOTOR: n=34 · +0.282R · t 1.28 · IC95 [-0.15, +0.71]" in text
    assert "H-B: n=5" in text and "Reglas intactas" in text
    assert "deja de valer" in alertas.build_forward_report({**res, "reglas_modificadas": ["setups.py"]})


# ---------------------------------------------------------------- aviso de «ya hay muestra para decidir»

def fwd(n, avg, t, old, new):
    return {"n": n, "avg_r": avg, "t_stat": t, "tramo_antiguo": {"avg_r": old}, "tramo_reciente": {"avg_r": new}}


def test_no_decision_alert_today():
    """Datos reales del 10-dic: motor 34 ops +0,28R t 1,28; H-B 5 ops. Nada que decidir aún."""
    res = {"reglas_modificadas": [], "MOTOR": fwd(34, 0.282, 1.28, 0.3, 0.25), "H-B": fwd(5, -0.217, -0.32, -0.1, -0.3)}
    assert alertas.decision_alerts(res) == []


def test_decision_alert_when_sample_is_reached():
    res = {"MOTOR": fwd(85, 0.30, 2.4, 0.2, 0.4), "H-B": fwd(30, -0.05, -0.4, 0.1, -0.2)}
    out = dict(alertas.decision_alerts(res))
    assert "PASA la puerta" in out["decision_MOTOR"] and "REAL_MICRO" in out["decision_MOTOR"]
    assert "NO pasa" in out["decision_H-B"]


def test_gate_needs_both_halves_positive():
    assert not alertas.forward_passes_gate(fwd(90, 0.3, 2.5, 0.6, -0.1))
    assert alertas.forward_passes_gate(fwd(90, 0.3, 2.5, 0.2, 0.4))


def test_early_signal_and_modified_rules():
    early = {"MOTOR": fwd(40, 0.45, 2.2, 0.4, 0.5), "H-B": fwd(10, 0.1, 1.0, 0.1, 0.1)}
    out = dict(alertas.decision_alerts(early))
    assert list(out) == ["temprana_MOTOR"] and "no actuar aún" in out["temprana_MOTOR"]
    assert alertas.decision_alerts({**early, "reglas_modificadas": ["setups.py"]}) == []


def test_access_link_keeps_the_key_after_the_hash():
    link = alertas.access_link("abc-DEF_123", "https://mt5-signals.vercel.app/")
    assert link == "https://mt5-signals.vercel.app/#clave=abc-DEF_123"
    assert alertas.access_link("a b/c+") .endswith("#clave=a%20b%2Fc%2B")   # nada se rompe con símbolos raros
    msg = alertas.access_link_message("k")
    assert "#clave=k" in msg and "No lo reenvíes" in msg
