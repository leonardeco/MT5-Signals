import json
import os
import time
import urllib.request
from datetime import datetime, timezone, timedelta
import MetaTrader5 as mt5

COLOMBIA_TZ = timezone(timedelta(hours=-5))
# El primero responde 429 con frecuencia. El segundo es el mismo calendario semanal de Forex Factory.
CALENDAR_URLS = (
    "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
    "https://cdn-nfs.faireconomy.media/ff_calendar_thisweek.json",
)
CALENDAR_REFRESH_SECONDS = 4 * 3600   # el feed limita peticiones frecuentes
CALENDAR_RETRY_SECONDS = 300          # tras un fallo, no reintentar en cada ciclo del escáner (bloquea 5 s)
CALENDAR_MAX_AGE_SECONDS = 12 * 3600  # sin datos más recientes que esto, se bloquea por seguridad
NEXT_EVENT_HORIZON_MINUTES = 24 * 60


def _high_impact(data) -> list[dict]:
    if not isinstance(data, list):
        raise ValueError("Formato de calendario inesperado")
    return [e for e in data if e.get("impact") == "High"]


def download_calendar() -> list[dict]:
    """Prueba cada fuente. Si la primera limita las peticiones, sirve la copia del mismo calendario."""
    errors = []
    for url in CALENDAR_URLS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                return _high_impact(json.loads(resp.read().decode("utf-8")))
        except Exception as e:
            errors.append(f"{url}: {e}")
    raise OSError("Calendario no disponible: " + "; ".join(errors))


INDEX_HINTS = ("US100", "USTEC", "NAS100", "NDX", "NQ100")
CURRENCIES = ("XAU", "XAG", "EUR", "GBP", "JPY", "USD", "AUD", "CAD", "CHF", "NZD")


HB_COMMENT_PREFIX = "H-B"  # hb_executor.TAG


def exposure_legs(symbol: str) -> set[str]:
    """Riesgos que mueve un símbolo: las dos divisas de un par, el oro, o el índice (US100 cuenta como índice)."""
    sym = symbol.upper()
    if any(h in sym for h in INDEX_HINTS):
        return {"US100"}
    return {c for c in CURRENCIES if c in sym} or {sym}


def exposure_check(symbol: str, open_symbols: list[str], max_per_leg: int) -> tuple[bool, str]:
    """Bloquea si alguna pata del símbolo ya está en max_per_leg símbolos con posición abierta (cualquier origen).
    Se cuentan símbolos distintos: las dos patas TP1/TP2 de una orden dividida son una sola exposición."""
    counts: dict[str, int] = {}
    for s in set(open_symbols):
        for leg in exposure_legs(s):
            counts[leg] = counts.get(leg, 0) + 1
    full = sorted(leg for leg in exposure_legs(symbol) if counts.get(leg, 0) >= max_per_leg)
    if full:
        return False, f"Exposición máxima en {', '.join(full)} ({max_per_leg} símbolos abiertos)"
    return True, "Exposición libre"


class MarketEnvironmentFilter:
    def __init__(self, session_start=2, session_end=16, news_window=15, max_usd_trades=2,
                 fetch=download_calendar, clock=time.time, cache_path: str | None = None):
        self.session_start_hour = session_start
        self.session_end_hour = session_end
        self.news_window_minutes = news_window
        self.max_usd_correlated_trades = max_usd_trades
        self._fetch = fetch
        self._clock = clock
        self._cache_path = cache_path
        self._cached_events = []
        self._last_success_ts = 0.0
        self._last_attempt_ts = 0.0
        self._load_disk_cache()

    def _load_disk_cache(self):
        """El feed responde 429 si se pide en cada arranque: la última descarga buena sobrevive a reinicios."""
        if not self._cache_path or not os.path.isfile(self._cache_path):
            return
        try:
            with open(self._cache_path, encoding="utf-8") as handle:
                saved = json.load(handle)
            fetched_at = float(saved["fetched_at"])
            events = saved["events"]
            if isinstance(events, list) and fetched_at <= self._clock():
                self._cached_events = events
                self._last_success_ts = fetched_at
        except Exception as e:
            print(f"[News] Caché del calendario ilegible, se ignora: {e}")

    def _save_disk_cache(self):
        if not self._cache_path:
            return
        tmp = f"{self._cache_path}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump({"fetched_at": self._last_success_ts, "events": self._cached_events}, handle)
            os.replace(tmp, self._cache_path)
        except OSError as e:
            print(f"[News] No se pudo guardar la caché del calendario: {e}")

    def _refresh_calendar(self):
        now = self._clock()
        if self._last_success_ts and now - self._last_success_ts < CALENDAR_REFRESH_SECONDS:
            return
        if self._last_attempt_ts and now - self._last_attempt_ts < CALENDAR_RETRY_SECONDS:
            return
        self._last_attempt_ts = now
        try:
            self._cached_events = self._fetch()
            self._last_success_ts = now
            self._save_disk_cache()
        except Exception as e:
            print(f"[News] No se pudo actualizar el calendario: {e}")

    def calendar_status(self) -> tuple[bool, str]:
        """(vigente, mensaje). Sin calendario reciente no se sabe si hay noticia: se trata como bloqueo."""
        if not self._last_success_ts:
            return False, "Calendario de noticias no disponible: auto-trading bloqueado por seguridad"
        age = self._clock() - self._last_success_ts
        if age > CALENDAR_MAX_AGE_SECONDS:
            return False, f"Calendario de noticias sin actualizar hace {age / 3600:.0f} h: auto-trading bloqueado por seguridad"
        return True, ""

    @staticmethod
    def _extract_currencies(symbol: str) -> set:
        sym = symbol.upper()
        curr = {"USD"}
        for c in ("EUR", "GBP", "JPY", "AUD", "CAD", "CHF", "NZD"):
            if c in sym:
                curr.add(c)
        return curr

    def evaluate_environment(self, symbol: str) -> dict:
        now_col = datetime.now(COLOMBIA_TZ)
        now_utc = datetime.now(timezone.utc)
        self._refresh_calendar()
        
        session_ok = self.session_start_hour <= now_col.hour < self.session_end_hour and now_col.weekday() < 5
        session_msg = "Dentro de sesión operativa" if session_ok else "Fuera de horario operativo"
        
        calendar_ok, calendar_msg = self.calendar_status()
        news_blocked = not calendar_ok
        news_msg = calendar_msg or "Sin noticias de alto impacto cercanas"
        relevant_currencies = self._extract_currencies(symbol)
        next_event = None
        nearest = None
        blocking = None

        for ev in (self._cached_events if calendar_ok else []):
            if ev.get("country", "").upper() not in relevant_currencies or not ev.get("date"):
                continue
            try:
                ev_time = datetime.fromisoformat(ev["date"]).astimezone(timezone.utc)
                diff = (ev_time - now_utc).total_seconds() / 60.0
            except Exception:
                continue
            if -self.news_window_minutes <= diff <= NEXT_EVENT_HORIZON_MINUTES and (nearest is None or abs(diff) < abs(nearest)):
                nearest = diff
                next_event = {
                    "country": ev.get("country", ""),
                    "title": ev.get("title", "Alto impacto"),
                    "minutes": int(round(diff)),
                }
            if abs(diff) <= self.news_window_minutes and (blocking is None or abs(diff) < abs(blocking[0])):
                blocking = (diff, ev)

        if blocking:
            news_blocked = True
            mins = int(round(blocking[0]))
            news_msg = f"Noticia {blocking[1]['country']} ({blocking[1].get('title', 'High Impact')}) en {mins} min"

        try:
            positions = mt5.positions_get() or []
        except Exception:
            positions = []
        # Exposición por estrategia (decisión del 10-dic-2026): las posiciones de H-B tienen su propio presupuesto
        positions = [p for p in positions if not str(getattr(p, "comment", "")).startswith(HB_COMMENT_PREFIX)]

        corr_ok, corr_msg = exposure_check(symbol, [p.symbol for p in positions], self.max_usd_correlated_trades)

        return {
            "allowed": session_ok and not news_blocked and corr_ok,
            "session_ok": session_ok,
            "session_message": session_msg,
            "news_blocked": news_blocked,
            "news_message": news_msg,
            "calendar_ok": calendar_ok,
            "correlation_ok": corr_ok,
            "correlation_message": corr_msg,
            "next_event": next_event,
        }


def desk_verdict(signals: list[dict], *, auto_demo: bool = False) -> dict:
    """Qué hace quien no quiere perder el capital: sin gatillo, sesión y calendario limpios, no hay entrada."""
    live = [s for s in signals if s.get("data_source") != "OFFLINE" and s.get("environment")]
    empty = {"symbol": None, "direction": None}

    if not live:
        return {
            **empty,
            "status": "SIN_DATOS",
            "headline": "Sin lectura de mercado",
            "detail": "El motor todavía no tiene precios de MetaTrader. No hay entrada.",
        }

    def env_of(sig: dict) -> dict:
        return sig.get("environment") or {}

    ready = [
        s for s in live
        if s.get("executable")
        and s.get("direction") in ("BUY", "SELL")
        and env_of(s).get("allowed")
        and not s.get("lot_exceeds_risk")
    ]
    if ready:
        sig = max(ready, key=lambda s: s.get("score") or 0)
        return {
            "status": "ENTRADA",
            "symbol": sig.get("symbol"),
            "direction": sig.get("direction"),
            "headline": f"Entrada lista: {sig.get('direction')} {sig.get('symbol')}",
            "detail": (
                "Gatillo M5 confirmado en horario y sin noticia de alto impacto: el bot ejecuta automáticamente en Demo (lote 1 %, TP1/TP2 y salida a las 8 h)."
                if auto_demo else
                "Gatillo de 5 minutos confirmado, dentro del horario y sin noticia de alto impacto. "
                "El backtest de este motor no demuestra ventaja: si entras, hazlo a mano, con el lote del 1 % y el stop del plan."
            ),
        }

    if not any(env_of(s).get("session_ok") for s in live):
        return {
            **empty,
            "status": "NO_OPERAR",
            "headline": "No operar: fuera de horario",
            "detail": (
                "Horario operativo intradía: lunes a viernes de 02:00 a 16:00 (hora de Colombia). "
                "Fuera de esa ventana el Motor Intradía espera la próxima apertura y H-B vigila el cierre diario D1."
            ),
        }

    if not any(env_of(s).get("calendar_ok", True) for s in live):
        msg = next((env_of(s).get("news_message") for s in live if env_of(s).get("news_message")), "")
        return {
            **empty,
            "status": "NO_OPERAR",
            "headline": "No operar: sin calendario de noticias",
            "detail": msg or "No se entra si no se sabe si hay un dato de alto impacto.",
        }

    blocked = [s for s in live if env_of(s).get("news_blocked") and env_of(s).get("calendar_ok", True)]
    watching = [
        s for s in live
        if s.get("direction") in ("BUY", "SELL")
        and s.get("state") in ("PREPARANDO", "EN_ZONA")
        and env_of(s).get("allowed")
    ]
    if watching:
        names = ", ".join(f"{s.get('symbol')} {s.get('state')}" for s in watching[:3])
        extra = ""
        if blocked:
            extra = " " + (env_of(blocked[0]).get("news_message") or "")
        return {
            **empty,
            "status": "ESPERAR",
            "headline": "Bot Demo vigilando setups en horario" if auto_demo else "Mercado operable, sin gatillo todavía",
            "detail": (
                f"Bot Demo activo mirando {names}. Abrirá la orden automáticamente cuando cierre el gatillo en M5.{extra}"
                if auto_demo else
                f"Horario y noticias permiten mirar {names}. "
                f"La entrada solo aparece cuando cierre el gatillo en M5.{extra}"
            ),
        }

    if blocked and len(blocked) == len(live):
        msg = env_of(blocked[0]).get("news_message") or "Noticia de alto impacto"
        return {
            **empty,
            "status": "NO_OPERAR",
            "headline": "No operar: noticia de alto impacto",
            "detail": f"{msg}. Se espera a que pasen 15 minutos del dato.",
        }

    if blocked:
        msg = env_of(blocked[0]).get("news_message") or "noticia de alto impacto"
        return {
            **empty,
            "status": "ESPERAR",
            "headline": "Mercado mixto: esperando setup limpio",
            "detail": f"Algunos pares están junto a una noticia ({msg}). En el resto no hay setup todavía.",
        }

    return {
        **empty,
        "status": "ESPERAR",
        "headline": "Bot Demo activo: escaneando mercados" if auto_demo else "Mercado tranquilo: no hay entrada",
        "detail": (
            "Sesión abierta (02:00 a 16:00 COL) y sin noticia cercana. Motor Intradía y H-B operarán solos en cuanto se confirme una entrada."
            if auto_demo else
            "Sesión abierta y sin noticia cercana, pero ningún par tiene un plan. No se opera por operar."
        ),
    }
