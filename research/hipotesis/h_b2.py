"""H-B2: la regla de H-B, sin tocar, en un universo NUEVO (validación fuera de muestra entre mercados).

Reutiliza research.hipotesis.h_b.tsmom_trades (congelado) tal cual. El universo y los costes los fija
research/hb2_datos.py con la regla del registro; aquí solo se leen.
"""
from __future__ import annotations

import json
import pickle
from pathlib import Path

from research.hipotesis.h_b import tsmom_trades

CACHE_DIR = Path(__file__).resolve().parents[1] / "cache"
UNIVERSE_PATH = CACHE_DIR / "hb2_universo.json"


SWAP_MODE_DISABLED = 0  # ENUM_SYMBOL_SWAP_MODE: el broker no cobra swap en ese símbolo


def effective_spec(spec: dict) -> dict:
    """Swap desactivado en el broker (modo 0) = swap cero. costs.py (congelado) no contempla ese modo, así que se
    expresa como swap de 0 puntos, que es exactamente lo que cobra el broker."""
    if spec.get("swap_mode") == SWAP_MODE_DISABLED:
        return {**spec, "swap_mode": 1, "swap_long": 0.0, "swap_short": 0.0}
    return spec


def run() -> list[dict]:
    universe = json.loads(UNIVERSE_PATH.read_text(encoding="utf-8"))
    trades = []
    for sym, spec in universe["incluidos"].items():
        with open(CACHE_DIR / f"rates_{sym}_D1.pkl", "rb") as f:
            v = pickle.load(f)
        trades += [{**t, "categoria": spec["categoria"]} for t in tsmom_trades(v["rates"], sym, effective_spec(spec))]
    return trades
