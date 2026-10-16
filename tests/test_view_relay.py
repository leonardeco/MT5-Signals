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
