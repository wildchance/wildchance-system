"""Volatility regime per market (skills: volatility-modeling, regime-detection, regime-awareness).

From daily closes:
  • realized vol  — 20-day standard deviation of daily returns
  • EWMA vol      — RiskMetrics λ = 0.94 (reacts fast to shocks)
  • vol cone      — where today's 20-day vol sits among the last year's 20-day vols (percentile)
  • vol trend     — 5-day vs 20-day vol: expanding (> 1.3) / contracting (< 0.7)

States (cone percentile): LOW < 20 · NORMAL · HIGH > 80 · EXTREME > 95.

Used as CONDITIONING, not as a timing signal (ml4t regime-awareness):
  • quiet filter  — LOW and contracting → "too quiet" (TP1 unlikely in a session)
  • stop sizes    — stop multiplier LOW 0.9 · NORMAL 1.0 · HIGH 1.2 · EXTREME 1.4 (+0.1 while
                    expanding). The EA widens its stop by it; risk-% sizing shrinks the lot, so
                    money at risk stays the same while noise no longer stops the trade out.
  • risk budget   — EXTREME × 0.6, HIGH × 0.85 on top of regime.budget
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional

LAMBDA = 0.94
STOP_MULT = {"LOW": 0.9, "NORMAL": 1.0, "HIGH": 1.2, "EXTREME": 1.4}
RISK_MULT = {"LOW": 1.0, "NORMAL": 1.0, "HIGH": 0.85, "EXTREME": 0.6}


def returns(closes: List[float]) -> List[float]:
    return [math.log(b / a) for a, b in zip(closes, closes[1:]) if a > 0 and b > 0]


def _std(x: List[float]) -> float:
    if len(x) < 2:
        return 0.0
    m = sum(x) / len(x)
    return math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1))


def ewma_vol(r: List[float], lam: float = LAMBDA) -> float:
    if not r:
        return 0.0
    var = r[0] ** 2
    for x in r[1:]:
        var = lam * var + (1 - lam) * x * x
    return math.sqrt(var)


def classify(closes: List[float]) -> Optional[Dict]:
    """Vol regime from oldest-first daily closes (needs ~120 days; best with 260+)."""
    r = returns(closes)
    if len(r) < 120:
        return None
    rv20 = [_std(r[i - 20:i]) for i in range(20, len(r) + 1)][-252:]
    now = rv20[-1]
    pct = round(100 * sum(1 for v in rv20 if v <= now) / len(rv20))
    v5 = _std(r[-5:])
    ratio = v5 / now if now else 1.0
    state = "EXTREME" if pct > 95 else "HIGH" if pct > 80 else "LOW" if pct < 20 else "NORMAL"
    trend = "expanding" if ratio > 1.3 else "contracting" if ratio < 0.7 else "steady"
    mult = STOP_MULT[state] + (0.1 if trend == "expanding" else 0.0)
    return {"state": state, "trend": trend, "pct": pct, "rv20_pct_day": round(100 * now, 3),
            "ewma_pct_day": round(100 * ewma_vol(r[-60:]), 3), "ratio_5_20": round(ratio, 2),
            "stop_mult": round(mult, 2), "risk_mult": RISK_MULT[state]}


def is_quiet(v: Optional[Dict]) -> bool:
    return bool(v) and v["state"] == "LOW" and v["trend"] == "contracting"


def line(v: Optional[Dict]) -> str:
    if not v:
        return ""
    return (f"🌊 Vol {v['state']} ({v['pct']}th pct, {v['trend']}) · stop ×{v['stop_mult']}"
            + (f" · risk ×{v['risk_mult']}" if v["risk_mult"] != 1.0 else ""))
