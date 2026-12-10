"""H-B2: el código mide exactamente lo registrado (regla congelada de H-B, universo nuevo y sin solapamiento)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from research import registry  # noqa: E402
from research import hb2_datos  # noqa: E402
from research.hipotesis import h_b, h_b2  # noqa: E402


def test_hb2_reuses_the_frozen_hb_rule():
    assert h_b2.tsmom_trades is h_b.tsmom_trades


def test_universe_never_overlaps_hb():
    candidates = {s for group in hb2_datos.CANDIDATOS.values() for s in group}
    assert not candidates & set(h_b.SYMBOLS)
    assert len(candidates) == 28


def test_universe_and_rules_match_the_registry():
    entry = registry.get("H-B2")
    assert entry and entry["tipo"] == "hipotesis"
    text = entry["hipotesis"]
    for sym in (s for group in hb2_datos.CANDIDATOS.values() for s in group):
        assert sym in text, sym
    assert "1500 sesiones" in text and hb2_datos.MIN_SESIONES == 1500
    assert "1,5 × mediana del spread" in text and hb2_datos.SPREAD_MULT == 1.5 and hb2_datos.SPREAD_DAYS == 2
    assert entry["criterio"] == registry.DEFAULT_CRITERIO


def test_research_uses_its_own_terminal_when_present(tmp_path):
    from research import data
    research, trading = tmp_path / "inv" / "terminal64.exe", tmp_path / "bot" / "terminal64.exe"
    assert data.choose_terminal(research, trading) == (trading, False)   # sin copia: el del bot (motor parado)
    research.parent.mkdir()
    research.touch()
    assert data.choose_terminal(research, trading) == (research, True)   # con copia: siempre la de investigación
