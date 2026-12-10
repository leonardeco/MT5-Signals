"""Publica una foto de solo lectura para la pestaña Mercado del celular. No acepta órdenes.

Para no agotar la cuota mensual gratuita de Vercel Blob (2 000 escrituras `put` al mes en el plan Hobby):
- el POST a /api/view se autentica con la clave del motor (`sync_token.local` / `MT5_SYNC_TOKEN`), nunca con la del
  celular (`viewer_token.local` / `VIEW_TOKEN`, que es solo de lectura);
- no sube velas simuladas cuando MT5 está desconectado (salvo un único aviso si acaba de desconectarse);
- solo publica cuando cambia algo relevante (estado de una señal, posiciones, pausa, kill switch) con un margen mínimo
  de `MIN_CHANGE_SECONDS`, o como refresco cada `SESSION_HEARTBEAT_SECONDS` únicamente con sesión activa;
- `QUANT_PUBLISH_VIEW=false` en `motor.env` desactiva por completo estas subidas a Blob (la pestaña Bot usa Neon).
"""
import json
import os
import secrets
import time
import urllib.request

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
VIEW_URL = os.environ.get("QUANT_VIEW_URL", "https://mt5-signals.vercel.app/api/view")
TOKEN_PATH = os.path.join(ROOT_DIR, "viewer_token.local")
SYNC_TOKEN_PATH = os.path.join(ROOT_DIR, "sync_token.local")
PUBLISH_EVERY_SECONDS = 5
MIN_CHANGE_SECONDS = 120
SESSION_HEARTBEAT_SECONDS = 1800
RETRY_SECONDS = 60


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


def load_sync_token(path: str | None = None) -> str:
    target = path or SYNC_TOKEN_PATH
    try:
        with open(target, encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def publish_enabled_from_env(environ=os.environ) -> bool:
    raw = environ.get("QUANT_PUBLISH_VIEW", "auto").strip().lower()
    return raw not in ("0", "false", "no", "off")


def view_signature(market: dict) -> tuple:
    """Huella del estado operativo relevante (ignora micro-variaciones de precio o flotante entre ciclos)."""
    risk = market.get("risk") or {}
    signals = tuple(
        (s.get("symbol"), s.get("direction"), s.get("state"))
        for s in (market.get("signals") or [])
    )
    positions = tuple(
        (p.get("ticket"), p.get("symbol"), p.get("type"), p.get("volume"), bool(p.get("is_breakeven")))
        for p in (market.get("positions") or [])
    )
    return (
        bool(market.get("mt5_connected")),
        bool(market.get("autotrading")),
        bool(market.get("paused")),
        bool(risk.get("locked")),
        signals,
        positions,
    )


def session_active(market: dict) -> bool:
    """¿Hay sesión operativa abierta en algún par o posiciones vivas que vigilar?"""
    if not market.get("mt5_connected"):
        return False
    if market.get("positions"):
        return True
    return any((s.get("environment") or {}).get("session_ok") for s in (market.get("signals") or []))


def publish_view(market: dict, token: str, url: str = VIEW_URL, opener=urllib.request.urlopen, now: float | None = None) -> None:
    body = dict(market)
    body["published_at"] = time.time() if now is None else now
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with opener(req, timeout=8) as resp:
            resp.read()
    except Exception as exc:
        if token and token in str(exc):
            raise RuntimeError(str(exc).replace(token, "<CLAVE>")) from None
        raise


class ViewPublisher:
    def __init__(self, sync_token: str | None = None, enabled: bool = True):
        self._token: str | None = None
        self._sync_token = sync_token
        self._enabled = enabled
        self._next = 0.0
        self._busy = False
        self._last_published_at = 0.0
        self._last_signature: tuple | None = None

    def token(self) -> str:
        if not self._token:
            self._token = ensure_view_token()
        return self._token

    def sync_token(self) -> str:
        if self._sync_token is None:
            self._sync_token = load_sync_token()
        return self._sync_token

    @property
    def publish_enabled(self) -> bool:
        return bool(self._enabled and self.sync_token())

    def due(self, now: float) -> bool:
        return not self._busy and now >= self._next

    def should_publish(self, market: dict, now: float) -> bool:
        """Política de ahorro de cuota en Vercel Blob: solo con cambios relevantes o pulso en sesión activa."""
        if not self.publish_enabled or not self.due(now):
            return False
        connected = bool(market.get("mt5_connected"))
        sig = view_signature(market)
        if not connected:
            # Sin MT5 nunca se suben velas simuladas; solo un único aviso si antes estaba conectado
            if self._last_signature is None or self._last_signature[0] is False:
                return False
        if self._last_signature is None:
            return True
        gap = now - self._last_published_at
        if sig != self._last_signature and gap >= MIN_CHANGE_SECONDS:
            return True
        if session_active(market) and gap >= SESSION_HEARTBEAT_SECONDS:
            return True
        return False

    def mark_started(self, now: float) -> None:
        self._busy = True
        self._next = now + PUBLISH_EVERY_SECONDS

    def finish(self, published_market: dict | None = None, now: float | None = None) -> None:
        self._busy = False
        if published_market is not None:
            self._last_signature = view_signature(published_market)
            self._last_published_at = time.time() if now is None else now
        elif now is not None:
            self._next = max(self._next, now + RETRY_SECONDS)

    def publish(self, market: dict) -> None:
        key = self.sync_token()
        if not key:
            raise RuntimeError("Sin sync_token.local para publicar en /api/view")
        publish_view(market, key)


def from_env(environ=os.environ, sync_token_path: str | None = None) -> ViewPublisher:
    return ViewPublisher(
        sync_token=load_sync_token(sync_token_path),
        enabled=publish_enabled_from_env(environ),
    )
