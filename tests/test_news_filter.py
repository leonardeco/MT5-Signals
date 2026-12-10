import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import news_filter  # noqa: E402
from news_filter import MarketEnvironmentFilter  # noqa: E402


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def failing_fetch(calls):
    def fetch():
        calls.append(1)
        raise OSError("sin red")
    return fetch


def event_in(minutes, country="USD"):
    when = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    return {"country": country, "title": "NFP", "impact": "High", "date": when.isoformat()}


def test_calendar_never_downloaded_blocks_trading():
    calls = []
    env = MarketEnvironmentFilter(fetch=failing_fetch(calls), clock=Clock()).evaluate_environment("EURUSD")
    assert env["news_blocked"] and not env["allowed"] and not env["calendar_ok"]
    assert "no disponible" in env["news_message"]


def test_failed_download_is_not_retried_every_cycle():
    calls, clock = [], Clock()
    f = MarketEnvironmentFilter(fetch=failing_fetch(calls), clock=clock)
    for _ in range(5):
        f.evaluate_environment("EURUSD")
    assert len(calls) == 1
    clock.t += news_filter.CALENDAR_RETRY_SECONDS + 1
    f.evaluate_environment("EURUSD")
    assert len(calls) == 2


def test_fresh_calendar_without_nearby_events_does_not_block_news():
    f = MarketEnvironmentFilter(fetch=lambda: [event_in(180)], clock=Clock())
    env = f.evaluate_environment("EURUSD")
    assert env["calendar_ok"] and not env["news_blocked"]


def test_nearby_high_impact_event_blocks():
    f = MarketEnvironmentFilter(fetch=lambda: [event_in(5)], clock=Clock())
    env = f.evaluate_environment("XAUUSD")
    assert env["news_blocked"] and "NFP" in env["news_message"]


def test_event_of_unrelated_currency_does_not_block():
    f = MarketEnvironmentFilter(fetch=lambda: [event_in(5, "AUD")], clock=Clock())
    assert not f.evaluate_environment("EURUSD")["news_blocked"]


def test_stale_calendar_blocks_after_max_age():
    clock, calls = Clock(), []
    ok = [True]

    def fetch():
        calls.append(1)
        if ok[0]:
            return []
        raise OSError("caído")

    f = MarketEnvironmentFilter(fetch=fetch, clock=clock)
    assert f.evaluate_environment("EURUSD")["calendar_ok"]
    ok[0] = False
    clock.t += news_filter.CALENDAR_MAX_AGE_SECONDS - 60      # aún vale la copia en caché
    assert f.evaluate_environment("EURUSD")["calendar_ok"]
    clock.t += 120
    env = f.evaluate_environment("EURUSD")
    assert not env["calendar_ok"] and env["news_blocked"] and "sin actualizar" in env["news_message"]


def test_calendar_survives_a_restart_without_downloading_again(tmp_path):
    cache, clock = str(tmp_path / "news.json"), Clock()
    MarketEnvironmentFilter(fetch=lambda: [event_in(5)], clock=clock, cache_path=cache).evaluate_environment("EURUSD")

    calls = []
    clock.t += 3600
    env = MarketEnvironmentFilter(fetch=failing_fetch(calls), clock=clock, cache_path=cache).evaluate_environment("EURUSD")
    assert env["calendar_ok"] and env["news_blocked"] and "NFP" in env["news_message"]
    assert calls == []


def test_disk_cache_still_expires_after_max_age(tmp_path):
    cache, clock = str(tmp_path / "news.json"), Clock()
    MarketEnvironmentFilter(fetch=lambda: [], clock=clock, cache_path=cache).evaluate_environment("EURUSD")
    clock.t += news_filter.CALENDAR_MAX_AGE_SECONDS + 60
    env = MarketEnvironmentFilter(fetch=failing_fetch([]), clock=clock, cache_path=cache).evaluate_environment("EURUSD")
    assert not env["calendar_ok"] and env["news_blocked"]


def test_calendar_uses_the_second_source_when_the_first_fails(monkeypatch):
    calls = []

    class Response:
        def read(self):
            return b'[{"impact":"High","country":"USD","title":"CPI","date":"2026-10-16T12:30:00-04:00"},{"impact":"Low","title":"ruido"}]'

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_open(req, timeout=5):
        calls.append(req.full_url)
        if len(calls) == 1:
            raise OSError("429")
        return Response()

    monkeypatch.setattr(news_filter.urllib.request, "urlopen", fake_open)
    events = news_filter.download_calendar()
    assert len(calls) == 2
    assert events == [{"impact": "High", "country": "USD", "title": "CPI", "date": "2026-10-16T12:30:00-04:00"}]


def test_next_high_impact_event_is_reported_before_it_blocks():
    f = MarketEnvironmentFilter(fetch=lambda: [event_in(90, "USD")], clock=Clock())
    env = f.evaluate_environment("EURUSD")
    assert not env["news_blocked"]
    assert env["next_event"]["title"] == "NFP"
    assert 80 <= env["next_event"]["minutes"] <= 100


def test_unreadable_disk_cache_is_ignored(tmp_path):
    cache = tmp_path / "news.json"
    cache.write_text("{roto", encoding="utf-8")
    env = MarketEnvironmentFilter(fetch=failing_fetch([]), clock=Clock(), cache_path=str(cache)).evaluate_environment("EURUSD")
    assert not env["calendar_ok"]


# ---------- Exposición por divisa ----------

from news_filter import desk_verdict, exposure_check, exposure_legs  # noqa: E402


def _sig(symbol="EURUSD", **overrides):
    base = {
        "symbol": symbol,
        "direction": "NEUTRAL",
        "data_source": "MT5",
        "executable": False,
        "state": "SIN_SETUP",
        "score": 40,
        "lot_exceeds_risk": False,
        "environment": {
            "allowed": True,
            "session_ok": True,
            "calendar_ok": True,
            "news_blocked": False,
            "news_message": "Sin noticias de alto impacto cercanas",
            "correlation_ok": True,
        },
    }
    base.update(overrides)
    return base


def test_verdict_without_prices_is_no_entry():
    verdict = desk_verdict([{"symbol": "EURUSD", "data_source": "OFFLINE", "direction": "NEUTRAL"}])
    assert verdict["status"] == "SIN_DATOS"


def test_verdict_outside_session_says_do_not_trade():
    verdict = desk_verdict([_sig(environment={
        "allowed": False, "session_ok": False, "calendar_ok": True, "news_blocked": False,
        "news_message": "", "correlation_ok": True,
    })])
    assert verdict["status"] == "NO_OPERAR"
    assert "horario" in verdict["headline"]


def test_verdict_blocks_when_the_calendar_is_down():
    verdict = desk_verdict([_sig(environment={
        "allowed": False, "session_ok": True, "calendar_ok": False, "news_blocked": True,
        "news_message": "Calendario de noticias no disponible", "correlation_ok": True,
    })])
    assert verdict["status"] == "NO_OPERAR"
    assert "calendario" in verdict["headline"]


def test_verdict_waits_for_the_trigger_when_the_market_is_clean():
    verdict = desk_verdict([_sig(direction="BUY", state="EN_ZONA")])
    assert verdict["status"] == "ESPERAR"
    assert "gatillo" in verdict["detail"]


def test_verdict_entry_requires_trigger_session_and_a_clear_calendar():
    clean = _sig(direction="BUY", state="ACTIVADA", executable=True, score=80)
    blocked = _sig("XAUUSD", direction="BUY", state="ACTIVADA", executable=True, score=90, environment={
        "allowed": False, "session_ok": True, "calendar_ok": True, "news_blocked": True,
        "news_message": "Noticia USD (NFP) en 3 min", "correlation_ok": True,
    })
    verdict = desk_verdict([blocked, clean])
    assert verdict["status"] == "ENTRADA"
    assert verdict["symbol"] == "EURUSD"
    assert verdict["direction"] == "BUY"


def test_verdict_news_window_blocks_every_pair():
    verdict = desk_verdict([_sig(environment={
        "allowed": False, "session_ok": True, "calendar_ok": True, "news_blocked": True,
        "news_message": "Noticia USD (NFP) en 3 min", "correlation_ok": True,
    })])
    assert verdict["status"] == "NO_OPERAR"
    assert "NFP" in verdict["detail"]


def test_exposure_legs():
    assert exposure_legs("EURUSD") == {"EUR", "USD"}
    assert exposure_legs("XAUUSD") == {"XAU", "USD"}
    assert exposure_legs("USTEC") == exposure_legs("US100") == {"US100"}
    assert exposure_legs("USDJPY.m") == {"USD", "JPY"}


def test_exposure_blocks_only_the_saturated_currency():
    ok, msg = exposure_check("GBPUSD", ["EURUSD", "XAUUSD"], 2)
    assert not ok and "USD" in msg
    assert exposure_check("US100", ["EURUSD", "XAUUSD"], 2)[0]      # el índice no comparte patas
    assert exposure_check("EURUSD", ["USTEC", "USTEC"], 2)[0]
    assert exposure_check("EURUSD", [], 2) == (True, "Exposición libre")
    assert exposure_check("GBPUSD", ["EURUSD", "EURUSD"], 2)[0]  # dos patas de la misma orden dividida


def test_session_covers_wall_street_close_and_verdict_reflects_auto_demo():
    f = MarketEnvironmentFilter(fetch=lambda: [], clock=Clock())
    assert (f.session_start_hour, f.session_end_hour) == (2, 16)
    ready = _sig(direction="BUY", state="ACTIVADA", executable=True, score=70)
    v_demo = desk_verdict([ready], auto_demo=True)
    assert v_demo["status"] == "ENTRADA" and "automáticamente en Demo" in v_demo["detail"]
    calm_demo = desk_verdict([_sig()], auto_demo=True)
    assert calm_demo["status"] == "ESPERAR" and "Bot Demo activo" in calm_demo["headline"]
