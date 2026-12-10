import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import view_relay  # noqa: E402


class Response:
    def __init__(self):
        self.body = b""

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_token_is_created_once_and_reused(tmp_path, monkeypatch):
    path = str(tmp_path / "viewer_token.local")
    monkeypatch.setattr(view_relay, "TOKEN_PATH", path)
    first = view_relay.ensure_view_token()
    second = view_relay.ensure_view_token()
    assert first == second
    assert len(first) >= 16


def test_publish_sends_the_snapshot_with_the_bearer_token():
    seen = {}

    def opener(req, timeout=8):
        seen["url"] = req.full_url
        seen["auth"] = req.get_header("Authorization")
        seen["body"] = json.loads(req.data.decode())
        seen["timeout"] = timeout
        return Response()

    view_relay.publish_view({"type": "MARKET_UPDATE", "signals": []}, "clave-secreta", url="https://panel.example/api/view", opener=opener, now=100.0)
    assert seen["url"] == "https://panel.example/api/view"
    assert seen["auth"] == "Bearer clave-secreta"
    assert seen["body"]["published_at"] == 100.0
    assert seen["body"]["type"] == "MARKET_UPDATE"
    assert seen["timeout"] == 8


def test_publisher_does_not_overlap_uploads():
    publisher = view_relay.ViewPublisher()
    assert publisher.due(10)
    publisher.mark_started(10)
    assert not publisher.due(12)
    publisher.finish()
    assert not publisher.due(14)
    assert publisher.due(15)


def _market(connected=True, state="EN_ZONA", session_ok=True, positions=None, profit=10.0):
    return {
        "mt5_connected": connected,
        "autotrading": True,
        "paused": False,
        "risk": {"locked": False},
        "account": {"equity": 100000 + profit},
        "signals": [{"symbol": "EURUSD", "direction": "BUY", "state": state, "environment": {"session_ok": session_ok}}],
        "positions": list(positions or []),
    }


def test_quota_policy_skips_offline_and_unchanged_ticks():
    pub = view_relay.ViewPublisher(sync_token="motor-secret-key", enabled=True)
    # 1. Al arrancar sin MT5 no sube velas simuladas
    assert not pub.should_publish(_market(connected=False), 100.0)

    # 2. Primera conexión real a MT5: publica de inmediato
    live = _market(connected=True, state="EN_ZONA", profit=5.0)
    assert pub.should_publish(live, 100.0)
    pub.mark_started(100.0)
    pub.finish(live, now=100.0)

    # 3. Micro-cambios de precio o profit flotante NO gastan escrituras en Vercel Blob
    assert not pub.should_publish(_market(connected=True, state="EN_ZONA", profit=42.5), 250.0)

    # 4. Cambio real de estado (EN_ZONA → ACTIVADA): respeta el enfriamiento de 120 s y luego publica
    activated = _market(connected=True, state="ACTIVADA")
    assert not pub.should_publish(activated, 100.0 + view_relay.MIN_CHANGE_SECONDS - 1)
    t_change = 100.0 + view_relay.MIN_CHANGE_SECONDS
    assert pub.should_publish(activated, t_change)
    pub.mark_started(t_change)
    pub.finish(activated, now=t_change)

    # 5. Pulso de 30 min solo si la sesión está activa; de noche o fin de semana sin posiciones no sube nada
    t_hb = t_change + view_relay.SESSION_HEARTBEAT_SECONDS
    assert pub.should_publish(activated, t_hb)
    assert not pub.should_publish(_market(connected=True, state="ACTIVADA", session_ok=False), t_hb)

    # 6. Si MT5 se desconecta, envía UN aviso de desconexión y luego calla hasta que vuelva
    t_off = t_change + view_relay.MIN_CHANGE_SECONDS
    off = _market(connected=False)
    assert pub.should_publish(off, t_off)
    pub.mark_started(t_off)
    pub.finish(off, now=t_off)
    assert not pub.should_publish(off, t_off + 3600.0)


def test_disabled_by_env_or_missing_sync_token():
    live = _market(connected=True)
    assert not view_relay.ViewPublisher(sync_token="", enabled=True).should_publish(live, 100.0)
    assert not view_relay.ViewPublisher(sync_token="clave", enabled=False).should_publish(live, 100.0)
    assert not view_relay.publish_enabled_from_env({"QUANT_PUBLISH_VIEW": "false"})
    assert view_relay.publish_enabled_from_env({"QUANT_PUBLISH_VIEW": "auto"})


def test_publish_redacts_secret_token_and_applies_retry_backoff():
    secret = "sync-token-super-secreto-123"

    def failing_opener(req, timeout=8):
        raise OSError(f"fallo con {req.get_header('Authorization')}")

    try:
        view_relay.publish_view({"type": "MARKET_UPDATE"}, secret, opener=failing_opener, now=50.0)
        assert False, "Debió propagar el error redactado"
    except RuntimeError as err:
        assert secret not in str(err) and "<CLAVE>" in str(err)

    pub = view_relay.ViewPublisher(sync_token=secret, enabled=True)
    pub.mark_started(100.0)
    pub.finish(None, now=100.0)
    assert not pub.due(100.0 + view_relay.RETRY_SECONDS - 1)
    assert pub.due(100.0 + view_relay.RETRY_SECONDS)
