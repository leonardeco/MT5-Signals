"""Datos de H-B2 (registro en research/registro_hipotesis.json). NO calcula ningún resultado.

Aplica la regla de universo y de costes fijada en el registro ANTES de mirar resultados:
- universo: la lista CANDIDATOS (instrumentos líquidos por categoría, sin los 5 de H-B) filtrada por existir en el
  broker y tener ≥ MIN_SESIONES sesiones D1 cerradas;
- coste extra por operación completa = 1,5 × mediana del spread real de los ticks de los últimos 2 días
  (se guarda en costes.json para que el laboratorio lo descuente igual que con cualquier símbolo);
- swap: el actual de MT5 (lo descuenta tsmom_trades con swap_cost_px_per_night, como en H-B).

Uso:  python -m research.hb2_datos
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from research.data import CACHE_DIR, connect, download_rates  # noqa: E402

COSTS_PATH = Path(__file__).resolve().parents[1] / "costes.json"
UNIVERSE_PATH = CACHE_DIR / "hb2_universo.json"
MIN_SESIONES = 1500
SPREAD_MULT = 1.5
SPREAD_DAYS = 2

CANDIDATOS = {
    "divisas": ["USDCHF", "USDCAD", "AUDUSD", "NZDUSD", "EURJPY", "EURGBP", "EURCHF", "GBPJPY", "AUDJPY", "CHFJPY",
                "EURAUD", "EURCAD", "GBPCHF", "AUDNZD", "CADJPY"],
    "metales": ["XAGUSD", "XPTUSD", "XPDUSD"],
    "indices": ["US500", "US30", "US2000", "DE40", "UK100", "JPN225", "FRA40", "EUSTX50", "AUS200", "HK50"],
}


def median_spread(mt5, broker: str) -> float | None:
    end = datetime.now(timezone.utc)
    ticks = mt5.copy_ticks_range(broker, end - timedelta(days=SPREAD_DAYS), end, mt5.COPY_TICKS_INFO)
    if ticks is None or not len(ticks):
        return None
    spreads = ticks["ask"] - ticks["bid"]
    spreads = spreads[spreads > 0]
    return float(np.median(spreads)) if len(spreads) else None


def cached_today(sym: str):
    """Reanudable: la historia guardada hoy no se vuelve a pedir (cada símbolo nuevo tarda minutos en el terminal)."""
    import pickle
    from research.data import rates_path
    path = rates_path(sym, "D1")
    if not path.exists() or datetime.fromtimestamp(path.stat().st_mtime).date() != datetime.now().date():
        return None
    with open(path, "rb") as f:
        return pickle.load(f)["rates"]


def prepare(mt5) -> dict:
    included, excluded = {}, {}
    for category, symbols in CANDIDATOS.items():
        for sym in symbols:
            if not mt5.symbol_select(sym, True) or mt5.symbol_info(sym) is None:
                excluded[sym] = "no existe en el broker"
                continue
            try:
                df = cached_today(sym)  # sin «or»: un DataFrame no tiene valor de verdad
                if df is None:
                    df = download_rates(mt5, sym, "D1")
            except Exception as e:  # noqa: BLE001
                excluded[sym] = f"sin historial D1: {e}"
                continue
            if len(df) < MIN_SESIONES:
                excluded[sym] = f"solo {len(df)} sesiones D1 (< {MIN_SESIONES})"
                continue
            info = mt5.symbol_info(sym)
            spread = median_spread(mt5, sym)
            if spread is None:
                excluded[sym] = "sin ticks para medir el spread"
                continue
            included[sym] = {
                "categoria": category, "broker": info.name, "sesiones": len(df),
                "desde": datetime.fromtimestamp(int(df["time"].iloc[0]), timezone.utc).date().isoformat(),
                "point": info.point, "digits": info.digits, "contract_size": info.trade_contract_size,
                "swap_long": info.swap_long, "swap_short": info.swap_short, "swap_mode": info.swap_mode,
                "spread_mediano": spread, "coste_extra_px": SPREAD_MULT * spread,
            }
    out = {"medido": datetime.now(timezone.utc).isoformat(timespec="seconds"), "min_sesiones": MIN_SESIONES,
           "incluidos": included, "excluidos": excluded}
    UNIVERSE_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    costs = json.loads(COSTS_PATH.read_text(encoding="utf-8"))
    for sym, spec in included.items():
        costs["simbolos"][sym] = {"spread_extra_px": spec["coste_extra_px"], "slippage_px": 0.0,
                                  "commission_usd_per_lot": 0.0, "contract_size": spec["contract_size"],
                                  "origen": f"H-B2: {SPREAD_MULT} × spread mediano de ticks, {out['medido'][:10]}"}
    COSTS_PATH.write_text(json.dumps(costs, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    mt5 = connect()  # terminal de investigación; sin él, exige el motor parado
    try:
        res = prepare(mt5)
    finally:
        mt5.shutdown()
    print(f"Incluidos ({len(res['incluidos'])}):")
    for s, v in res["incluidos"].items():
        print(f"  {s:8s} {v['categoria']:8s} {v['sesiones']} sesiones desde {v['desde']} · coste {v['coste_extra_px']:.6g}")
    print(f"Excluidos ({len(res['excluidos'])}):")
    for s, why in res["excluidos"].items():
        print(f"  {s:8s} {why}")
