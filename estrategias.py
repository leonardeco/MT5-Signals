"""Etapas por estrategia (fase 4 del plan): SOMBRA → ENSAYO_DEMO → REAL_MICRO → REAL.

Reglas (constitución 1, enmendada el 10-dic-2026):
- SOMBRA: nunca envía órdenes. Es la etapa inicial y a la que se vuelve ante cualquier duda.
- ENSAYO_DEMO: opera sola SOLO en una cuenta demo, aunque no tenga ventaja demostrada, para medir la ejecución
  real. En una cuenta real no envía nada.
- REAL_MICRO / REAL: requieren la puerta de evidencia de la estrategia, ≥ 30 planes cerrados en la etapa anterior
  sin degradación y MT5_ALLOW_REAL. Riesgo 0,25 % y 1 % por operación.
- SUBIR de etapa siempre lo decide el dueño (panel local). BAJAR es automático: si el R medio en vivo cae por
  debajo del esperado menos 2 errores estándar con n ≥ 20, la estrategia vuelve a SOMBRA.

Todo aquí es puro (sin MT5 ni base de datos) para poder probarlo; main.py guarda las etapas en bot_settings.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Optional

MOTOR, HB = "MOTOR", "H-B"
STRATEGIES = (MOTOR, HB)
NAMES = {MOTOR: "Motor intradía (M15/M5)", HB: "H-B · tendencia 12 meses (D1)"}

SOMBRA, ENSAYO_DEMO, REAL_MICRO, REAL = "SOMBRA", "ENSAYO_DEMO", "REAL_MICRO", "REAL"
STAGES = (SOMBRA, ENSAYO_DEMO, REAL_MICRO, REAL)
# Multiplicador sobre el riesgo base del 1 % del balance por operación
RISK_FACTOR = {SOMBRA: 0.0, ENSAYO_DEMO: 1.0, REAL_MICRO: 0.25, REAL: 1.0}

MIN_PLANS_TO_PROMOTE = 30
DEGRADE_MIN_N = 20


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize(raw: Optional[dict]) -> dict:
    """Etapas guardadas + valores por defecto (SOMBRA) para las estrategias que falten o estén mal guardadas."""
    out = {}
    for s in STRATEGIES:
        item = (raw or {}).get(s) or {}
        stage = item.get("stage") if item.get("stage") in STAGES else SOMBRA
        out[s] = {"stage": stage, "since": item.get("since"), "reason": item.get("reason") or "etapa inicial"}
    return out


def can_send(stage: str, account: dict, allow_real: bool) -> tuple[bool, str]:
    """¿Puede esta etapa enviar órdenes con la cuenta conectada? (además de las puertas de cuenta y pausa)."""
    if stage == SOMBRA:
        return False, "en sombra: mide sin enviar órdenes"
    if not account.get("known"):
        return False, "sin datos de la cuenta"
    if account.get("demo"):
        return True, "cuenta demo"
    if stage == ENSAYO_DEMO:
        return False, "el ensayo solo opera en cuenta demo"
    if not allow_real:
        return False, "cuenta real sin MT5_ALLOW_REAL"
    return True, "cuenta real autorizada"


def motor_signal_allowed(stage: str, demo: bool, history_ok: bool) -> bool:
    """Constitución 1 para el motor intradía: en ensayo y demo no exige la puerta del backtest; en real, siempre."""
    if stage == ENSAYO_DEMO:
        return bool(demo)
    if stage in (REAL_MICRO, REAL):
        return bool(history_ok)
    return False


def live_stats(rs: list[float]) -> dict:
    n = len(rs)
    if n == 0:
        return {"n": 0, "avg_r": None, "se": None}
    avg = sum(rs) / n
    sd = math.sqrt(sum((r - avg) ** 2 for r in rs) / (n - 1)) if n > 1 else 0.0
    return {"n": n, "avg_r": round(avg, 3), "se": round(sd / math.sqrt(n), 3) if n > 1 else None}


def degraded(rs: list[float], expected_r: float, min_n: int = DEGRADE_MIN_N) -> bool:
    """Vivo claramente peor que lo esperado: media < esperado − 2 errores estándar, con n ≥ min_n."""
    st = live_stats(rs)
    if st["n"] < min_n or st["se"] is None:
        return False
    return st["avg_r"] < expected_r - 2 * st["se"]


def hb_evidence_ok(forward_results: Optional[dict]) -> bool:
    """Puerta de evidencia de H-B: la prueba a futuro (sin costes inventados ni reglas tocadas) con n ≥ 30,
    media positiva y t ≥ 2."""
    res = (forward_results or {}).get(HB) or {}
    if (forward_results or {}).get("reglas_modificadas"):
        return False
    return (res.get("n") or 0) >= 30 and (res.get("avg_r") or 0) > 0 and (res.get("t_stat") or 0) >= 2


def check_transition(current: str, target: str, *, demo: bool, allow_real: bool, evidence_ok: bool,
                     live_rs: list[float], expected_r: float) -> tuple[bool, str]:
    """¿Puede el dueño mover la estrategia de `current` a `target`? Devuelve (permitido, motivo)."""
    if target not in STAGES:
        return False, f"Etapa desconocida: {target}"
    if target == current:
        return False, f"Ya está en {target}"
    if target == SOMBRA:
        return True, "vuelta a sombra"
    if target == ENSAYO_DEMO:
        if not demo:
            return False, "El ensayo solo se activa con una cuenta demo conectada"
        return True, "ensayo en demo (decisión del dueño, constitución 1)"
    order = STAGES.index
    if order(target) != order(current) + 1:
        return False, f"No se salta etapas: de {current} solo se puede subir a {STAGES[order(current) + 1]}"
    if not evidence_ok:
        return False, "La estrategia no pasa su puerta de evidencia: no puede operar con dinero real"
    if not allow_real:
        return False, "Falta MT5_ALLOW_REAL=true en motor.env"
    if len(live_rs) < MIN_PLANS_TO_PROMOTE:
        return False, f"Hacen falta {MIN_PLANS_TO_PROMOTE} planes cerrados en {current} (hay {len(live_rs)})"
    if degraded(live_rs, expected_r, min_n=1):
        return False, "En vivo rinde peor que el backtest (media < esperado − 2 errores estándar)"
    return True, f"{current} → {target} con evidencia y {len(live_rs)} planes"


def scale_volume(volume: float, stage: str, vmin: float, step: float) -> Optional[float]:
    """Volumen del 1 % llevado al riesgo de la etapa (hacia abajo, al paso del broker). None si no llega al mínimo."""
    factor = RISK_FACTOR.get(stage, 0.0)
    if factor <= 0 or volume <= 0:
        return None
    if step <= 0:
        step = 0.01
    v = math.floor(volume * factor / step + 1e-9) * step
    if v < vmin - 1e-12:
        return None
    decimals = max(0, -int(math.floor(math.log10(step)))) if step < 1 else 0
    return round(v, decimals)
