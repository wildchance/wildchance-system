"""Elliott wave scout — an automatic, rule-checked wave read for every market (D1 + W1).

Swing pivots come from an ATR zigzag; the last few pivots are tested against the core
Elliott rules, most-complete structure first:

  impulse complete   0-1-2-3-4-5 done        → expect a correction against it (bias −trend)
  wave 5             0-1-2-3-4, now pushing   → late trend, smaller target (bias trend)
  ABC complete       A-B-C done              → trend resumes (bias = before the ABC)
  wave 3 / wave C    0-1-2, price past 1      → the strongest momentum leg (bias trend)
                     (wave 3 when it goes WITH the higher-timeframe trend, wave C against)

Rules enforced: wave 2 never retraces all of wave 1 · wave 3 is never the shortest ·
wave 4 never enters wave 1's territory · B retraces 38.2-88.6 % of A · C is 0.618-1.618 × A.
Each read carries Fibonacci targets, an invalidation level and a confidence — it is a
confluence input (council agent 'elliott', /waves), never a trigger on its own.
"""

from __future__ import annotations

import time
from typing import Dict, List, Optional, Tuple

from decouple import config

ZZ_ATR = {"D1": float(config("ELLIOTT_ZZ_ATR_D1", default="3.0")),
          "W1": float(config("ELLIOTT_ZZ_ATR_W1", default="2.0"))}
VOTE_MIN_CONF = float(config("ELLIOTT_VOTE_MIN_CONF", default="0.55"))
Pivot = Tuple[int, float, str]                      # (bar index, price, 'H' | 'L')


# ── swings ────────────────────────────────────────────────────────────────────────
def atr(bars: List[Dict], n: int = 14) -> float:
    trs = []
    for i in range(1, len(bars)):
        h, lo, pc = bars[i]["high"], bars[i]["low"], bars[i - 1]["close"]
        trs.append(max(h - lo, abs(h - pc), abs(lo - pc)))
    tail = trs[-n:]
    return sum(tail) / len(tail) if tail else 0.0


def zigzag(bars: List[Dict], dev: float) -> List[Pivot]:
    """Alternating swing highs/lows; a swing ends when price reverses by ``dev`` (price units)."""
    if len(bars) < 3 or dev <= 0:
        return []
    piv: List[Pivot] = []
    trend = 0
    hi_i, lo_i = 0, 0
    for i, b in enumerate(bars):
        if b["high"] >= bars[hi_i]["high"]:
            hi_i = i
        if b["low"] <= bars[lo_i]["low"]:
            lo_i = i
        if trend >= 0 and bars[hi_i]["high"] - b["low"] >= dev and hi_i < i:
            if trend == 0 or not piv or piv[-1][2] != "H":
                piv.append((hi_i, bars[hi_i]["high"], "H"))
            trend, lo_i = -1, i
        elif trend <= 0 and b["high"] - bars[lo_i]["low"] >= dev and lo_i < i:
            if trend == 0 or not piv or piv[-1][2] != "L":
                piv.append((lo_i, bars[lo_i]["low"], "L"))
            trend, hi_i = 1, i
    out: List[Pivot] = []
    for p in piv:                                   # keep strict alternation (extreme wins)
        if out and out[-1][2] == p[2]:
            better = (p[1] > out[-1][1]) if p[2] == "H" else (p[1] < out[-1][1])
            if better:
                out[-1] = p
            continue
        out.append(p)
    return out


def weekly(bars: List[Dict]) -> List[Dict]:
    import datetime as dt
    wk: Dict[str, Dict] = {}
    for b in bars:
        d = dt.date.fromisoformat(b["d"])
        k = (d - dt.timedelta(days=d.weekday())).isoformat()
        w = wk.get(k)
        if not w:
            wk[k] = {"d": k, "open": b["open"], "high": b["high"], "low": b["low"], "close": b["close"]}
        else:
            w["high"], w["low"], w["close"] = max(w["high"], b["high"]), min(w["low"], b["low"]), b["close"]
    return [wk[k] for k in sorted(wk)]


# ── counts ────────────────────────────────────────────────────────────────────────
def _ret(a: float, b: float, c: float) -> float:
    """How much of move a→b the move b→c gives back (0..)."""
    return abs(c - b) / abs(b - a) if b != a else 0.0


def _impulse_ok(p: List[float], s: int) -> bool:
    """p0..p5 (or p0..p4 for an unfinished 5) obeys the three hard impulse rules."""
    w = [s * (p[i + 1] - p[i]) for i in range(len(p) - 1)]
    if not (w[0] > 0 and w[1] < 0 and w[2] > 0 and w[3] < 0):
        return False
    if abs(w[1]) >= w[0]:                            # wave 2 beyond the start of wave 1
        return False
    if s * (p[4] - p[1]) <= 0:                      # wave 4 inside wave 1's territory
        return False
    if len(p) == 6:
        if w[4] <= 0:
            return False
        return not (w[2] < w[0] and w[2] < w[4])    # wave 3 not the shortest
    return True


def classify(piv: List[Pivot], price: float, htf: int = 0, leg_ext: Optional[float] = None) -> Dict:
    """Best-fitting current wave read. ``htf``: +1/−1 higher-timeframe trend (0 unknown);
    ``leg_ext``: furthest price of the unfinished leg since the last pivot."""
    pr = [x[1] for x in piv]
    none = {"label": "no clear count", "bias": 0, "conf": 0.0, "targets": [], "invalidation": None}
    if len(pr) < 3:
        return none
    # 1. impulse complete (last 6 pivots), price now moving against it
    if len(pr) >= 6:
        p = pr[-6:]
        s = 1 if p[1] > p[0] else -1
        if _impulse_ok(p, s) and s * (price - p[5]) < 0:
            size = abs(p[5] - p[0])
            return {"label": "impulse complete → correction", "bias": -s, "conf": 0.55,
                    "targets": [round(p[5] - s * f * size, 5) for f in (0.382, 0.5, 0.618)],
                    "invalidation": p[5], "pivots": p}
    # 2. wave 5 under way (last 5 pivots valid, price past wave 4 in the trend direction)
    if len(pr) >= 5:
        p = pr[-5:]
        s = 1 if p[1] > p[0] else -1
        if _impulse_ok(p, s) and s * (price - p[4]) > 0:
            w1 = abs(p[1] - p[0])
            return {"label": "wave 5 (late trend)", "bias": s, "conf": 0.5,
                    "targets": [round(p[4] + s * f * w1, 5) for f in (0.618, 1.0)],
                    "invalidation": p[4], "pivots": p}
    # 3. ABC complete (last 4 pivots), price resuming the prior direction
    if len(pr) >= 4:
        p = pr[-4:]
        t = 1 if p[0] > p[1] else -1                 # trend that the ABC corrected (A goes against it)
        a = abs(p[1] - p[0])
        b_r, c_len = _ret(p[0], p[1], p[2]), abs(p[3] - p[2])
        if (0.382 <= b_r <= 0.886 and 0.618 * a <= c_len <= 1.618 * a and -t * (p[3] - p[1]) > 0
                and t * (price - p[3]) > 0 and (htf == 0 or htf == t)):
            return {"label": "ABC complete → trend resumes", "bias": t, "conf": 0.55 + (0.1 if htf == t else 0),
                    "targets": [round(p[0], 5), round(p[3] + t * 1.618 * a, 5)],
                    "invalidation": p[3], "pivots": p}
    # 4. wave 3 / wave C: 0-1-2 with price beyond 1
    p = pr[-3:]
    s = 1 if p[1] > p[0] else -1
    r2 = _ret(p[0], p[1], p[2])
    if 0.236 <= r2 < 1.0 and s * (price - p[1]) > 0:
        w1 = abs(p[1] - p[0])
        with_htf = htf == s
        label = "wave 3 (momentum)" if (with_htf or htf == 0) else "wave C (counter-trend leg)"
        ext = (1.618, 2.618) if label.startswith("wave 3") else (1.0, 1.618)
        return {"label": label, "bias": s, "conf": 0.6 + (0.1 if with_htf else 0),
                "targets": [round(p[2] + s * f * w1, 5) for f in ext], "invalidation": p[2], "pivots": p}
    # 5. unfinished leg that already broke the previous swing → trend leg (wave 3 / C) in progress
    if len(pr) >= 3 and leg_ext is not None:
        s = -1 if piv[-1][2] == "H" else 1
        if s * (leg_ext - pr[-2]) > 0:
            a = abs(pr[-2] - pr[-3])
            return {"label": "trend leg in progress (wave 3/C)", "bias": s, "conf": 0.55 + (0.1 if htf == s else 0),
                    "targets": [round(pr[-1] + s * f * a, 5) for f in (1.0, 1.618)],
                    "invalidation": pr[-1], "pivots": pr[-3:]}
    # 6. pullback inside the last leg, in the direction of the higher timeframe
    if len(pr) >= 2:
        s = 1 if pr[-1] > pr[-2] else -1
        leg = abs(pr[-1] - pr[-2])
        rr = _ret(pr[-2], pr[-1], price)
        if (htf == 0 or htf == s) and 0.1 <= rr <= 0.786 and leg:
            return {"label": "pullback in trend (wave 2/4 or B)", "bias": s, "conf": 0.45,
                    "targets": [round(pr[-1], 5), round(pr[-1] + s * 0.382 * leg, 5)],   # retest, then extend
                    "invalidation": round(pr[-1] - s * 0.786 * leg, 5), "pivots": pr[-2:],
                    "pullback_zone": sorted(round(pr[-1] - s * f * leg, 5) for f in (0.382, 0.618))}
    return {**none, "pivots": p}


def fib_grid(piv: List[Pivot]) -> Dict[str, float]:
    """Retracements + extensions of the last completed swing — the confluence grid."""
    if len(piv) < 2:
        return {}
    a, b = piv[-2][1], piv[-1][1]
    d = b - a
    return {f"{k}": round(b - d * k, 5) for k in (0.382, 0.5, 0.618, 0.786)} | \
        {f"ext{k}": round(a + d * k, 5) for k in (1.272, 1.618)}


def htf_trend(bars: List[Dict]) -> int:
    """+1 / −1 from price vs the 40-week (≈200-day) average and its slope; 0 when mixed."""
    if len(bars) < 210:
        return 0
    closes = [b["close"] for b in bars]
    sma = sum(closes[-200:]) / 200
    prev = sum(closes[-210:-10]) / 200
    up, dn = closes[-1] > sma and sma > prev, closes[-1] < sma and sma < prev
    return 1 if up else -1 if dn else 0


def read(bars: List[Dict]) -> Dict:
    """D1 + W1 wave reads for one market from oldest-first daily bars."""
    if len(bars) < 60:
        return {"ok": False, "reason": f"only {len(bars)} daily bars"}
    price = bars[-1]["close"]
    htf = htf_trend(bars)
    wk = weekly(bars)
    out = {"ok": True, "price": price, "htf_trend": htf}
    for tf, bb in (("W1", wk), ("D1", bars)):
        dev = ZZ_ATR[tf] * atr(bb)
        piv = zigzag(bb[:-1], dev) if len(bb) > 20 else []
        ext = None
        if piv:
            after = bb[piv[-1][0] + 1:]
            if after:
                ext = min(b["low"] for b in after) if piv[-1][2] == "H" else max(b["high"] for b in after)
        c = classify(piv, price, htf, ext)
        out[tf] = {**c, "grid": fib_grid(piv), "swings": len(piv)}
    d1, w1 = out["D1"]["bias"], out["W1"]["bias"]
    out["bias"] = d1 if d1 and d1 != -w1 else (w1 if not d1 else 0)
    out["aligned"] = bool(d1 and d1 == w1)
    return out


def vote(r: Optional[Dict], side: str) -> Tuple[int, str]:
    """Council: FOR when D1 or W1 agrees with confidence and neither opposes; AGAINST only when
    BOTH timeframes point the other way (riding against the larger wave); otherwise abstain."""
    if not r or not r.get("ok"):
        return 0, "no wave read"
    want = 1 if side == "BUY" else -1
    d1, w1 = r["D1"], r["W1"]
    why = f"D1 {d1['label']} · W1 {w1['label']}"
    agree = [x for x in (d1, w1) if x["bias"] == want]
    oppose = [x for x in (d1, w1) if x["bias"] == -want]
    if agree and not oppose and max(x["conf"] for x in agree) >= VOTE_MIN_CONF:
        return 1, why
    if len(oppose) == 2 and min(x["conf"] for x in oppose) >= 0.45:
        return -1, why
    return 0, why


_cache: Dict[str, Tuple[float, Dict]] = {}


async def for_symbol(symbol: str, force: bool = False) -> Dict:
    sym = symbol.upper().replace("/", "").split(".")[0]
    hit = _cache.get(sym)
    if hit and not force and time.time() - hit[0] < 6 * 3600:
        return hit[1]
    from services import signal_lab
    r = read(await signal_lab._daily(sym, 500))
    r["symbol"] = sym
    _cache[sym] = (time.time(), r)
    return r


def line(r: Dict) -> str:
    if not r.get("ok"):
        return f"{r.get('symbol', '?')}: {r.get('reason')}"
    arrow = {1: "🟢", -1: "🔴", 0: "⚪"}
    d1, w1 = r["D1"], r["W1"]
    tg = ", ".join(f"{t:,.5g}" for t in d1.get("targets") or [])
    inv = f" · invalid {d1['invalidation']:,.5g}" if d1.get("invalidation") else ""
    return (f"{arrow[r['bias']]} {r['symbol']} {'✅aligned ' if r['aligned'] else ''}"
            f"W1: {w1['label']} | D1: {d1['label']}" + (f" → {tg}" if tg else "") + inv)
