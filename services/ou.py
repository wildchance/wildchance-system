"""Ornstein–Uhlenbeck mean reversion — single markets and pairs (cointegration-analysis skill).

    dX = θ(μ − X)dt + σ dW      fitted as the AR(1) regression  X[t+1] = a + b·X[t] + ε
      θ = −ln b (per day) · half-life = ln 2 / θ · μ = a / (1 − b)
      equilibrium σ_eq = std(ε) / √(1 − b²) · z = (X − μ) / σ_eq
      pull t-stat = (b − 1) / se(b)  (Dickey–Fuller style; more negative = stronger pull)

Single markets (X = log price over WINDOW days):
    REVERTING  t ≤ −2.86 and half-life ≤ MAX_HL   → fades are valid; TP at μ, time stop 2×HL
    WEAK       t ≤ −2.0                            → fades allowed at a lower score
    TRENDING   otherwise                           → no reliable pull: don't fade
Pairs (X = log A − β·log B, β by OLS; Engle–Granger 5 % critical ≈ −3.37):
    gold/silver · EURUSD/GBPUSD · US500/US100 — |z| ≥ 2 with a real pull = snap-back setup,
    exit at z = 0, stop at |z| ≥ 3.5 or after 2 × half-life.
"""

from __future__ import annotations

import math
import time
from typing import Dict, List, Optional, Tuple

from decouple import config

WINDOW = int(config("OU_WINDOW", default="90"))
MAX_HL = float(config("OU_MAX_HALF_LIFE", default="15"))
T_REVERT, T_WEAK, T_COINT = -2.86, -2.0, -3.37
PAIRS = [("XAUUSD", "XAGUSD", "Gold / Silver"), ("EURUSD", "GBPUSD", "EUR / GBP"),
         ("US500", "US100", "S&P 500 / Nasdaq 100")]
ENTRY_Z, STOP_Z = 2.0, 3.5


def _ols(x: List[float], y: List[float]) -> Optional[Tuple[float, float, float, List[float]]]:
    """y = a + b·x → (a, b, se_b, residuals)."""
    n = len(x)
    if n < 10:
        return None
    mx, my = sum(x) / n, sum(y) / n
    sxx = sum((v - mx) ** 2 for v in x)
    if sxx <= 0:
        return None
    b = sum((xi - mx) * (yi - my) for xi, yi in zip(x, y)) / sxx
    a = my - b * mx
    res = [yi - (a + b * xi) for xi, yi in zip(x, y)]
    s2 = sum(r * r for r in res) / (n - 2)
    return a, b, math.sqrt(s2 / sxx), res


def fit(series: List[float]) -> Optional[Dict]:
    """OU fit of a series (oldest first)."""
    if len(series) < 30:
        return None
    o = _ols(series[:-1], series[1:])
    if not o:
        return None
    a, b, se, res = o
    t = (b - 1) / se if se else 0.0
    if not 0 < b < 1:
        return {"b": round(b, 4), "t": round(t, 2), "theta": None, "half_life": None, "mu": None,
                "sigma_eq": None, "z": None, "state": "TRENDING"}
    theta = -math.log(b)
    sd = math.sqrt(sum(r * r for r in res) / (len(res) - 2))
    sig_eq = sd / math.sqrt(1 - b * b)
    mu = a / (1 - b)
    hl = math.log(2) / theta
    z = (series[-1] - mu) / sig_eq if sig_eq else 0.0
    state = "REVERTING" if t <= T_REVERT and hl <= MAX_HL else "WEAK" if t <= T_WEAK else "TRENDING"
    return {"b": round(b, 4), "t": round(t, 2), "theta": round(theta, 4), "half_life": round(hl, 1),
            "mu": mu, "sigma_eq": sig_eq, "z": round(z, 2), "state": state}


def fit_prices(closes: List[float], window: int = WINDOW) -> Optional[Dict]:
    """OU on log prices; μ and the ±1/±2 equilibrium bands are returned in PRICE terms."""
    xs = [math.log(c) for c in closes[-window:] if c > 0]
    f = fit(xs)
    if not f or f["mu"] is None:
        return f
    f["mean"] = round(math.exp(f["mu"]), 6)
    f["bands"] = {k: round(math.exp(f["mu"] + k * f["sigma_eq"]), 6) for k in (-2, -1, 1, 2)}
    return f


def fade_gate(f: Optional[Dict], side: str) -> Tuple[bool, str]:
    """May a mean-reversion fade be taken? Returns (allowed, note)."""
    if not f:
        return True, "[OU] no fit"
    if f["state"] == "TRENDING":
        return False, f"[OU] trending — no reliable pull (t {f['t']}), don't fade"
    note = f"[OU] {f['state'].lower()} · half-life {f['half_life']} d · z {f['z']:+} · time stop ≈ {2 * f['half_life']:.0f} d"
    stretched_ok = (side == "SELL" and f["z"] > 0) or (side == "BUY" and f["z"] < 0)
    if not stretched_ok:
        return False, f"[OU] price is on the wrong side of its mean (z {f['z']:+}) for a {side} fade"
    return True, note


def vote(f: Optional[Dict], side: str) -> Tuple[int, str]:
    """Council 'meanrev': in a REVERTING market stretched ≥ 1.5 σ_eq, FOR the trade back toward
    the mean and AGAINST the trade that chases the stretch; abstain otherwise."""
    if not f or f.get("z") is None or f["state"] != "REVERTING":
        return 0, f"OU {f['state'].lower() if f else 'n/a'}"
    want = 1 if side == "BUY" else -1
    why = f"OU reverting, half-life {f['half_life']} d, z {f['z']:+}"
    if abs(f["z"]) < 1.5:
        return 0, why
    toward_mean = -1 if f["z"] > 0 else 1
    return (1 if want == toward_mean else -1), why


# ── pairs ─────────────────────────────────────────────────────────────────────────
def fit_pair(a: List[float], b: List[float], window: int = WINDOW) -> Optional[Dict]:
    """Spread = log A − β·log B (β by OLS over the window), OU-fitted; Engle–Granger test."""
    n = min(len(a), len(b), window)
    if n < 40:
        return None
    la, lb = [math.log(x) for x in a[-n:]], [math.log(x) for x in b[-n:]]
    o = _ols(lb, la)
    if not o:
        return None
    alpha, beta, _, _ = o
    spread = [x - beta * y for x, y in zip(la, lb)]
    f = fit(spread)
    if not f:
        return None
    f["beta"] = round(beta, 4)
    f["cointegrated"] = f["t"] <= T_COINT
    return f


def pair_signal(f: Optional[Dict]) -> Dict:
    if not f or f.get("z") is None:
        return {"action": "none", "why": "no fit"}
    if not f["cointegrated"] or (f["half_life"] or 99) > MAX_HL * 2:
        return {"action": "none", "why": f"not cointegrated now (t {f['t']}, half-life {f['half_life']})"}
    z = f["z"]
    if abs(z) >= STOP_Z:
        return {"action": "stand aside", "why": f"z {z:+} beyond the {STOP_Z} stop — relationship may be breaking"}
    if z >= ENTRY_Z:
        return {"action": "SELL spread", "legs": "sell A / buy B×β", "why": f"z {z:+} ≥ {ENTRY_Z}"}
    if z <= -ENTRY_Z:
        return {"action": "BUY spread", "legs": "buy A / sell B×β", "why": f"z {z:+} ≤ −{ENTRY_Z}"}
    return {"action": "none", "why": f"z {z:+} inside ±{ENTRY_Z}"}


async def _closes(sym: str, n: int = 260) -> Dict[str, float]:
    from services import signal_lab
    return {b["d"]: b["close"] for b in await signal_lab._daily(sym, n)}


async def scan_pairs() -> List[Dict]:
    out = []
    for a, b, name in PAIRS:
        ca, cb = await _closes(a), await _closes(b)
        days = sorted(set(ca) & set(cb))                 # same dates only (no look-ahead mixing)
        f = fit_pair([ca[d] for d in days], [cb[d] for d in days])
        out.append({"pair": f"{a}/{b}", "name": name, "fit": f, "signal": pair_signal(f)})
    return out


_cache: Dict[str, Tuple[float, Optional[Dict]]] = {}


async def for_symbol(symbol: str) -> Optional[Dict]:
    sym = symbol.upper().replace("/", "").split(".")[0]
    hit = _cache.get(sym)
    if hit and time.time() - hit[0] < 6 * 3600:
        return hit[1]
    from services import signal_lab
    bars = await signal_lab._daily(sym, WINDOW + 10)
    f = fit_prices([b["close"] for b in bars]) if bars else None
    _cache[sym] = (time.time(), f)
    return f


def fmt(x: float) -> str:
    return f"{x:,.0f}" if abs(x) >= 1000 else f"{x:,.2f}" if abs(x) >= 10 else f"{x:.5f}"


def line(sym: str, f: Optional[Dict]) -> str:
    if not f or f.get("z") is None:
        return f"{sym}: {f['state'].lower() if f else 'no data'}"
    icon = {"REVERTING": "🧲", "WEAK": "〰️", "TRENDING": "🚀"}[f["state"]]
    return (f"{icon} {sym}: {f['state'].lower()} · half-life {f['half_life']} d · mean {fmt(f['mean'])} · "
            f"z {f['z']:+} (±2σ {fmt(f['bands'][-2])}–{fmt(f['bands'][2])})")


def pairs_text(rows: List[Dict]) -> str:
    lines = ["🔗 Pairs (OU on the log spread, Engle–Granger)"]
    for r in rows:
        f, s = r["fit"], r["signal"]
        if not f:
            lines.append(f"• {r['name']}: no data")
            continue
        lines.append(f"• {r['name']} ({r['pair']}): β {f['beta']} · t {f['t']} "
                     f"{'✅ cointegrated' if f['cointegrated'] else '✗ not cointegrated'} · half-life {f['half_life']} d · "
                     f"z {f['z']:+} → {s['action']}" + (f" ({s.get('legs')})" if s.get("legs") else ""))
    lines.append(f"Entry |z| ≥ {ENTRY_Z}, exit at z 0, stop |z| ≥ {STOP_Z} or 2 × half-life.")
    return "\n".join(lines)
