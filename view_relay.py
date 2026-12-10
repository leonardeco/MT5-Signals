"""Publica una foto de solo lectura para el celular. No acepta órdenes."""
import json
import os
import secrets
import time
import urllib.request

VIEW_URL = os.environ.get("QUANT_VIEW_URL", "https://mt5-signals.vercel.app/api/view")
TOKEN_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "viewer_token.local")
PUBLISH_EVERY_SECONDS = 5


def ensure_view_token(path: str | None = None) -> str:
    # Sin valor por defecto fijo: TOKEN_PATH se lee al llamar (los tests lo cambian y nunca tocan el archivo real)
    path = path or TOKEN_PATH
    if os.path.isfile(path):
        saved = open(path, encoding="utf-8").read().strip()
        if saved:
            return saved
    token = secrets.token_urlsafe(18)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(token)
    os.replace(tmp, path)
    return token


def publish_view(market: dict, token: str, url: str = VIEW_URL, opener=urllib.request.urlopen, now: float | None = None) -> None:
    body = dict(market)
    body["published_at"] = time.time() if now is None else now
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    with opener(req, timeout=8) as resp:
        resp.read()


class ViewPublisher:
    def __init__(self):
        self._token: str | None = None
        self._next = 0.0
        self._busy = False

    def token(self) -> str:
        if not self._token:
            self._token = ensure_view_token()
        return self._token

    def due(self, now: float) -> bool:
        return not self._busy and now >= self._next

    def mark_started(self, now: float) -> None:
        self._busy = True
        self._next = now + PUBLISH_EVERY_SECONDS

    def finish(self) -> None:
        self._busy = False

    def publish(self, market: dict) -> None:
        publish_view(market, self.token())
