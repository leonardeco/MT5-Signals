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


def run() -> list[dict]:
    universe = json.loads(UNIVERSE_PATH.read_text(encoding="utf-8"))
    trades = []
    for sym, spec in universe["incluidos"].items():
        with open(CACHE_DIR / f"rates_{sym}_D1.pkl", "rb") as f:
            v = pickle.load(f)
        trades += [{**t, "categoria": spec["categoria"]} for t in tsmom_trades(v["rates"], sym, spec)]
    return trades
