"""Range map — how far a move can still reach this day / week / month / year.

Three layers, all from point-in-time daily bars (nothing a trader could not have known):

1. Volatility clustering → EXPECTED RANGE per period
   D / W / M: EWMA of recent realised period ranges blended with the long-run median
   (big ranges cluster, but volatility mean-reverts). Y: Brownian range 1.596·σ·√252 from
   EWMA daily vol. Then: used so far, and the reach left in each direction:
       up reach   = period low  + expected range
       down reach = period high − expected range
2. CBDR-style SD ladder off each period's OPENING box (W: Monday, M: first week, Y: January)
   → the nearest ladder level to each reach = where the move most likely stalls.
3. ICT weekly profile (Mon→Fri behaviour vs premium/discount of the higher-timeframe range):
   Classic Tuesday low/high of the week · Wednesday low/high of the week · Wednesday weekly
   reversal · Consolidation Thursday reversal · Consolidation midweek rally/decline ·
   Seek & destroy Friday / neutral. The profile says whether the week's wick extreme is
   probably already printed — and the same logic one level up says whether the MONTH's is.
   Hit rates per profile are measured on the market's own history (classify at Wednesday's
   close with bars up to then, check whether that extreme survived to Friday).

Feeds: /range, the morning checklist, and the council gate ("weekly range exhausted").
"""

from __future__ import annotations

import datetime as dt
import math
import statistics
import time
from typing import Dict, List, Optional, Tuple

PERIODS = {"D": 1, "W": 5, "M": 21, "Y": 252}
EXHAUSTED = 0.95                 # ≥ 95 % of the expected weekly range used in that direction
TOL_X = 0.10                     # equal-lows / retest tolerance = 10 % of the expected weekly range


# ── bars → periods ────────────────────────────────────────────────────────────────
def _date(b: Dict) -> dt.date:
    d = dt.date.fromisoformat(str(b["d"])[:10])
    return d + dt.timedelta(days=1) if d.weekday() == 6 else d      # Sunday session → Monday


def wd(b: Dict) -> int:
    """Profile day: Mon 0 … Fri 4. Crypto trades 7 days: Sunday opens the week (counted with
    Monday by _date) and Saturday closes it (counted with Friday)."""
    i = _date(b).weekday()
    return 4 if i == 5 else i


def periods(bars: List[Dict], kind: str) -> List[Dict]:
    """Group oldest-first daily bars into W / M / Y periods (open, high, low, close, days)."""
    out: Dict[str, Dict] = {}
    for b in bars:
        d = _date(b)
        key = {"W": (d - dt.timedelta(days=d.weekday())).isoformat(), "M": d.strftime("%Y-%m"),
               "Y": str(d.year), "D": d.isoformat()}[kind]
        p = out.get(key)
        if not p:
            out[key] = {"key": key, "open": b["open"], "high": b["high"], "low": b["low"], "close": b["close"],
                        "days": [b]}
        else:
            p["high"], p["low"], p["close"] = max(p["high"], b["high"]), min(p["low"], b["low"]), b["close"]
            p["days"].append(b)
    return [out[k] for k in sorted(out)]


# ── 1. expected range (volatility clustering) ─────────────────────────────────────
def expected_range(hist: List[Dict], span: int) -> Optional[float]:
    """Relative range (fraction of open) expected for the NEXT period: EWMA of the last
    periods' ranges, blended 60/40 with the long-run median (vol clusters, then reverts)."""
    rel = [(p["high"] - p["low"]) / p["open"] for p in hist if p["open"]]
    if len(rel) < 4:
        return None
    a = 2 / (span + 1)
    ew = rel[0]
    for r in rel[1:]:
        ew = a * r + (1 - a) * ew
    return 0.6 * ew + 0.4 * statistics.median(rel)


def yearly_expected(bars: List[Dict]) -> Optional[float]:
    closes = [b["close"] for b in bars]
    r = [math.log(b / a) for a, b in zip(closes, closes[1:]) if a > 0 and b > 0][-120:]
    if len(r) < 40:
        return None
    var = r[0] ** 2
    for x in r[1:]:
        var = 0.94 * var + 0.06 * x * x
    return 1.596 * math.sqrt(var) * math.sqrt(252)


def reach(cur: Dict, exp_rel: float) -> Dict:
    exp_abs = exp_rel * cur["open"]
    used = cur["high"] - cur["low"]
    return {"expected": round(exp_abs, 5), "used": round(used, 5),
            "used_pct": round(100 * used / exp_abs) if exp_abs else None,
            "up_reach": round(cur["low"] + exp_abs, 5), "down_reach": round(cur["high"] - exp_abs, 5),
            "high": cur["high"], "low": cur["low"], "open": cur["open"]}


# ── 2. SD ladder off the opening box ──────────────────────────────────────────────
def opening_box(cur: Dict, kind: str) -> Optional[Tuple[float, float]]:
    days = cur["days"]
    n = {"W": 1, "M": 5, "Y": 21}.get(kind)
    if not n or len(days) < n:
        return None
    first = days[:n]
    return max(b["high"] for b in first), min(b["low"] for b in first)


def nearest_level(levels: Dict[str, float], target: float, tol: float) -> Optional[Dict]:
    best = min(levels.items(), key=lambda kv: abs(kv[1] - target), default=None)
    if not best or abs(best[1] - target) > tol:
        return None
    return {"sd": sd_label(float(best[0])), "price": best[1]}


def sd_label(k: float) -> str:
    """Ladder key → words: 0 = box high, −1 = box low, +k above the high, −k below the low."""
    if k == 0:
        return "box high"
    if k == -1:
        return "box low"
    if -1 < k < 0:
        return "box mid" if k == -0.5 else "inside box"
    return f"+{k:g} SD" if k > 0 else f"−{-k - 1:g} SD"


# ── 3. ICT weekly profile ─────────────────────────────────────────────────────────
def premium_discount(price: float, hi: float, lo: float) -> str:
    if hi <= lo:
        return "eq"
    pos = (price - lo) / (hi - lo)
    return "premium" if pos > 0.55 else "discount" if pos < 0.45 else "eq"


def classify_week(days: List[Dict], trend: int, htf_hi: float, htf_lo: float, exp_w: float) -> Dict:
    """Profile from this week's bars so far (Mon=0 …). ``trend`` +1/−1/0 = higher-timeframe bias;
    ``exp_w`` = expected weekly range in price. Returns name, side, extreme_in, note."""
    by = {}
    for b in days:
        by.setdefault(wd(b), []).append(b)
    seen = sorted(by)
    if not seen:
        return {"name": "no bars yet", "side": 0, "extreme_in": None}
    hi = max(b["high"] for b in days)
    lo = min(b["low"] for b in days)
    day_hi = max(seen, key=lambda w: max(b["high"] for b in by[w]))
    day_lo = min(seen, key=lambda w: min(b["low"] for b in by[w]))
    price = days[-1]["close"]
    today = seen[-1]
    pd_lo = premium_discount(lo, htf_hi, htf_lo)
    pd_hi = premium_discount(hi, htf_hi, htf_lo)

    def rng(ws):
        bs = [b for w in ws for b in by.get(w, [])]
        return (max(b["high"] for b in bs) - min(b["low"] for b in bs)) if bs else 0.0
    tight = lambda ws: exp_w and rng(ws) < 0.5 * exp_w          # noqa: E731 consolidation test
    up = trend >= 0

    if up:
        if day_lo == 1 and price > lo and today >= 1:
            return {"name": "Classic Tuesday Low of the Week", "side": 1, "extreme_in": ("low", lo),
                    "note": "weekly low likely printed Tuesday — look for longs, target the weekly high"}
        if day_lo == 2 and today >= 2:
            rev = tight([0, 1]) and pd_lo == "discount"
            return {"name": "Wednesday Weekly Bullish Reversal" if rev else "Wednesday Low of the Week",
                    "side": 1, "extreme_in": ("low", lo),
                    "note": "sell stops taken into discount midweek → strong rally" if rev
                    else "weekly low likely printed Wednesday"}
        if today >= 3 and tight([0, 1, 2]):
            if day_lo == 3 and price > lo:
                return {"name": "Consolidation Thursday Bullish Reversal", "side": 1, "extreme_in": ("low", lo),
                        "note": "Mon–Wed range, Thursday (news) sweep of the low, then reversal up"}
            if day_hi == today and today in (3, 4) and price > rng([0, 1, 2]) + lo:
                name = "Seek & Destroy Bullish Friday" if today == 4 and tight([0, 1, 2, 3]) else \
                    "Consolidation Midweek Rally"
                return {"name": name, "side": 1, "extreme_in": ("low", lo),
                        "note": "consolidation broken upward — continuation into Friday"
                        + (" (low-probability profile)" if today == 4 else "")}
    if trend <= 0:
        if day_hi == 1 and price < hi and today >= 1:
            return {"name": "Classic Tuesday High of the Week", "side": -1, "extreme_in": ("high", hi),
                    "note": "weekly high likely printed Tuesday — look for shorts, target the weekly low"}
        if day_hi == 2 and today >= 2:
            rev = tight([0, 1]) and pd_hi == "premium"
            return {"name": "Wednesday Weekly Bearish Reversal" if rev else "Wednesday High of the Week",
                    "side": -1, "extreme_in": ("high", hi),
                    "note": "buy stops taken into premium midweek → strong decline" if rev
                    else "weekly high likely printed Wednesday"}
        if today >= 3 and tight([0, 1, 2]):
            if day_hi == 3 and price < hi:
                return {"name": "Consolidation Thursday Bearish Reversal", "side": -1, "extreme_in": ("high", hi),
                        "note": "Mon–Wed range, Thursday (news) sweep of the high, then reversal down"}
            if day_lo == today and today in (3, 4):
                name = "Neutral-Low Probability (bearish Friday)" if today == 4 and tight([0, 1, 2, 3]) else \
                    "Consolidation Midweek Decline"
                return {"name": name, "side": -1, "extreme_in": ("high", hi),
                        "note": "consolidation broken downward — continuation into Friday"
                        + (" (low-probability profile)" if today == 4 else "")}
    if today <= 1:
        return {"name": "forming (Mon–Tue)", "side": 0, "extreme_in": None,
                "note": "too early — watch for the Tuesday low/high in the direction of the trend"}
    return {"name": "Neutral / no clear profile", "side": 0, "extreme_in": None,
            "note": "range-bound week — stops on both sides; trade the edges or stand aside"}


def conditions(days: List[Dict], prev_tail: List[Dict], tol: float,
               closes: Optional[List[float]] = None) -> List[str]:
    """Confirmation conditions on the bars so far (no future bars):
    Monday vs Sunday's range (swept & reclaimed / broken / inside) where a Sunday session exists;
    Tuesday's low/high: swept & reclaimed (failed sweep) · broken (closed through) ·
    retested & held · untested; and double / triple bottoms or tops at the week's extreme
    (touches within ``tol``, counting the previous week's last two days)."""
    out: List[str] = []
    tue = [b for b in days if wd(b) == 1]
    later = [b for b in days if wd(b) >= 2]
    if tue and later:
        tl, th = min(b["low"] for b in tue), max(b["high"] for b in tue)
        if any(b["close"] < tl for b in later):
            out.append("Tue low broken")
        elif any(b["low"] < tl for b in later):
            out.append("Tue low swept & reclaimed")
        elif any(b["low"] <= tl + tol for b in later):
            out.append("Tue low retested & held")
        else:
            out.append("Tue low untested")
        if any(b["close"] > th for b in later):
            out.append("Tue high broken")
        elif any(b["high"] > th for b in later):
            out.append("Tue high swept & rejected")
        elif any(b["high"] >= th - tol for b in later):
            out.append("Tue high retested & held")
        else:
            out.append("Tue high untested")
    # Sunday→Monday (crypto, or brokers with a Sunday session): did Monday raid Sunday's range?
    raw = lambda b: dt.date.fromisoformat(str(b["d"])[:10]).weekday()      # noqa: E731
    sun = [b for b in days if raw(b) == 6]
    mon = [b for b in days if raw(b) == 0]
    if sun and mon:
        sl, sh = min(b["low"] for b in sun), max(b["high"] for b in sun)
        ml, mh, mc = min(b["low"] for b in mon), max(b["high"] for b in mon), mon[-1]["close"]
        if mc < sl:
            out.append("Mon broke Sun low")
        elif ml < sl:
            out.append("Mon swept Sun low & reclaimed")
        if mc > sh:
            out.append("Mon broke Sun high")
        elif mh > sh:
            out.append("Mon swept Sun high & rejected")
        if ml >= sl and mh <= sh:
            out.append("Mon inside Sun range")
    # 30-day momentum (29-Nov test: gold profiles held 79 % with it, 33 % against; BTC 52 % vs 41 %)
    if closes and len(closes) > 31 and closes[-31]:
        roc = closes[-1] / closes[-31] - 1
        out.append("30d momentum up" if roc > 0 else "30d momentum down")
    pool = prev_tail[-2:] + days
    if len(pool) >= 2 and tol > 0:
        lo, hi = min(b["low"] for b in pool), max(b["high"] for b in pool)
        nb = sum(1 for b in pool if b["low"] <= lo + tol)
        nt = sum(1 for b in pool if b["high"] >= hi - tol)
        if nb >= 3:
            out.append("triple bottom")
        elif nb == 2:
            out.append("double bottom")
        if nt >= 3:
            out.append("triple top")
        elif nt == 2:
            out.append("double top")
    return out


def _trend(daily: List[Dict]) -> int:
    closes = [b["close"] for b in daily]
    if len(closes) < 60:
        return 0
    s20, s60 = sum(closes[-20:]) / 20, sum(closes[-60:]) / 60
    return 1 if closes[-1] > s20 > s60 else -1 if closes[-1] < s20 < s60 else 0


def profile_hit_rates(bars: List[Dict], weeks: int = 104) -> Dict[str, Dict]:
    """Point-in-time test: classify each past week at WEDNESDAY's close (bars up to then only)
    and check whether the extreme it says is 'in' survived to the week's end."""
    wk = periods(bars, "W")
    out: Dict[str, Dict] = {}
    for i in range(max(13, len(wk) - weeks), len(wk) - 1):
        w = wk[i]
        days_to_wed = [b for b in w["days"] if wd(b) <= 2]
        if len(days_to_wed) < 3:
            continue
        before = [b for p in wk[max(0, i - 13):i] for b in p["days"]]
        if len(before) < 60:
            continue
        htf_hi, htf_lo = max(b["high"] for b in before[-20:]), min(b["low"] for b in before[-20:])
        exp_rel = expected_range(wk[max(0, i - 26):i], 6) or 0
        c = classify_week(days_to_wed, _trend(before + days_to_wed), htf_hi, htf_lo, exp_rel * w["open"])
        if not c.get("extreme_in"):
            continue
        kind, lvl = c["extreme_in"]
        held = (w["low"] >= lvl) if kind == "low" else (w["high"] <= lvl)
        s = out.setdefault(c["name"], {"n": 0, "held": 0, "by_condition": {}})
        s["n"] += 1
        s["held"] += int(held)
        for cond in conditions(days_to_wed, before, TOL_X * exp_rel * w["open"],
                               [b["close"] for b in before + days_to_wed]):
            cs = s["by_condition"].setdefault(cond, {"n": 0, "held": 0})
            cs["n"] += 1
            cs["held"] += int(held)
    for s in out.values():
        s["hit"] = round(s["held"] / s["n"], 2)
        s["hit_low"] = wilson_low(s["held"], s["n"])
        for cs in s["by_condition"].values():
            cs["hit"] = round(cs["held"] / cs["n"], 2)
            cs["hit_low"] = wilson_low(cs["held"], cs["n"])
    return out


def wilson_low(held: int, n: int, z: float = 1.64) -> float:
    """95 %-one-sided lower bound of a hit rate — 3/3 is NOT 100 %, it is ≥ ~53 %."""
    if not n:
        return 0.0
    p = held / n
    den = 1 + z * z / n
    centre = p + z * z / (2 * n)
    return round(max(0.0, (centre - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / den), 2)


def best_condition(stats: Optional[Dict], present: List[str], min_n: int = 4) -> Optional[Tuple[str, Dict]]:
    """Of the conditions present NOW, the one with the most informative history for this profile."""
    if not stats:
        return None
    cands = [(c, stats["by_condition"][c]) for c in present
             if c in stats.get("by_condition", {}) and stats["by_condition"][c]["n"] >= min_n]
    return max(cands, key=lambda kv: abs(kv[1]["hit"] - stats["hit"]), default=None)


# ── assemble ──────────────────────────────────────────────────────────────────────
def build(bars: List[Dict], symbol: str = "") -> Dict:
    if len(bars) < 120:
        return {"ok": False, "symbol": symbol, "reason": f"only {len(bars)} daily bars"}
    from cbdr.engine import sd_ladder
    price = bars[-1]["close"]
    out: Dict = {"ok": True, "symbol": symbol, "price": price, "periods": {}}
    for kind, span in (("D", 10), ("W", 6), ("M", 4)):
        ps = periods(bars, kind)
        cur, hist = ps[-1], ps[:-1][-60:]
        exp = expected_range(hist, span)
        if exp:
            out["periods"][kind] = reach(cur, exp)
    yp = periods(bars, "Y")
    ye = yearly_expected(bars)
    if ye and yp:
        out["periods"]["Y"] = reach(yp[-1], ye)
    for kind in ("W", "M", "Y"):
        p = out["periods"].get(kind)
        cur = periods(bars, kind)[-1]
        box = opening_box(cur, kind)
        if not p or not box:
            continue
        lad = sd_ladder(box[0], box[1])
        tol = 0.15 * p["expected"]
        p["box"] = [box[1], box[0]]
        p["up_stall"] = nearest_level(lad["levels"], p["up_reach"], tol)
        p["down_stall"] = nearest_level(lad["levels"], p["down_reach"], tol)
    wk = periods(bars, "W")
    before = [b for p in wk[-14:-1] for b in p["days"]]
    htf_hi = max(b["high"] for b in before[-20:]) if before else price
    htf_lo = min(b["low"] for b in before[-20:]) if before else price
    w = out["periods"].get("W") or {}
    out["profile"] = classify_week(wk[-1]["days"], _trend(bars), htf_hi, htf_lo, w.get("expected") or 0)
    out["conditions"] = conditions(wk[-1]["days"], before, TOL_X * (w.get("expected") or 0),
                                   [b["close"] for b in bars])
    out["premium_discount"] = premium_discount(price, htf_hi, htf_lo)
    out["hit_rates"] = profile_hit_rates(bars)
    try:                                                  # mean-reverting or trending right now?
        from services import ou
        out["ou"] = ou.fit_prices([b["close"] for b in bars])
    except Exception:
        out["ou"] = None
    return out


def exhausted(r: Dict, side: str) -> Optional[str]:
    """Council: block a trade that chases a week whose expected range is already used up in
    its direction (price at/after the projected weekly reach)."""
    w = (r or {}).get("periods", {}).get("W")
    if not w or not w.get("expected"):
        return None
    price = r["price"]
    if side == "BUY" and price >= w["low"] + EXHAUSTED * w["expected"]:
        return f"weekly range used up upward ({w['used_pct']}% of ≈{w['expected']:,.5g}) — late to buy"
    if side == "SELL" and price <= w["high"] - EXHAUSTED * w["expected"]:
        return f"weekly range used up downward ({w['used_pct']}% of ≈{w['expected']:,.5g}) — late to sell"
    return None


_cache: Dict[str, Tuple[float, Dict]] = {}


async def for_symbol(symbol: str, force: bool = False) -> Dict:
    sym = symbol.upper().replace("/", "").split(".")[0]
    hit = _cache.get(sym)
    if hit and not force and time.time() - hit[0] < 1800:
        return hit[1]
    from services import signal_lab
    r = build(await signal_lab._daily(sym, 800), sym)
    _cache[sym] = (time.time(), r)
    return r


def fmt(x: float) -> str:
    return f"{x:,.0f}" if abs(x) >= 1000 else f"{x:,.2f}" if abs(x) >= 10 else f"{x:.5f}"


def text(r: Dict) -> str:
    if not r.get("ok"):
        return f"📏 {r.get('symbol')}: {r.get('reason')}"
    f = fmt
    names = {"D": "Day", "W": "Week", "M": "Month", "Y": "Year"}
    lines = [f"📏 {r['symbol']} range map · {f(r['price'])} ({r['premium_discount']} of the 20-day range)"]
    for k in ("D", "W", "M", "Y"):
        p = r["periods"].get(k)
        if not p:
            continue
        st = lambda s: f" [{s['sd']} {f(s['price'])}]" if s else ""   # noqa: E731
        up = f"↑ {f(p['up_reach'])}{st(p.get('up_stall'))}" if p["up_reach"] > r["price"] else "↑ reached"
        dn = f"↓ {f(p['down_reach'])}{st(p.get('down_stall'))}" if p["down_reach"] < r["price"] else "↓ reached"
        tag = " — range EXCEEDED, extension mode" if (p["used_pct"] or 0) >= 100 else ""
        lines.append(f"{names[k]}: expected ≈{f(p['expected'])} · used {p['used_pct']}%{tag} · {up} · {dn}")
    if r.get("ou"):
        from services import ou as _ou
        lines.append(_ou.line("OU", r["ou"]).replace("OU: ", "OU ", 1))
    pr = r["profile"]
    hr = r["hit_rates"].get(pr["name"])
    lines.append(f"🗓 Weekly profile: {pr['name']}" + (f" — held {round(100 * hr['hit'])}% of {hr['n']} past weeks"
                                                     f" (≥{round(100 * hr['hit_low'])}% at 95 %)" if hr else ""))
    if r.get("conditions"):
        lines.append(f"   conditions now: {', '.join(r['conditions'])}")
    bc = best_condition(hr, r.get("conditions") or [])
    if bc:
        lines.append(f"   with '{bc[0]}': held {round(100 * bc[1]['hit'])}% of {bc[1]['n']} past weeks"
                     f" (≥{round(100 * bc[1]['hit_low'])}% at 95 %)" + (" — small sample" if bc[1]["n"] < 10 else ""))
    if pr.get("note"):
        lines.append(f"   {pr['note']}")
    if pr.get("extreme_in"):
        k, lvl = pr["extreme_in"]
        lines.append(f"   weekly {k} likely in at {f(lvl)} (wick extreme)")
    lines.append("Reach = how far the period typically travels; stalls = SD levels off the opening box.")
    return "\n".join(lines)


# ── Asian range projection (vol forecast × Asian box SD ladder) ──────────────────
# 29-Nov test (382 days each): the forecast ATR14 ÷ Asian box ranks how far London/NY extend the
# box — rank corr BTC +0.42, gold +0.27. Small-forecast days reach +2 SD 6–9 %, large ones 29–34 %.
ASIA_START_H = 19                       # Asian box: 19:00–24:00 New York (previous evening)
SESSION_END_H = 16                      # London + New York until 16:00 NY
SD_LEVELS = (1, 2, 3, 4)


def _ny_days(bars30: List[Dict]) -> Dict:
    from zoneinfo import ZoneInfo
    ny = ZoneInfo("America/New_York")
    days: Dict = {}
    for b in bars30:
        days.setdefault(b["t"].astimezone(ny).date(), []).append(b)
    return days


def asian_history(bars30: List[Dict]) -> List[Tuple[float, float]]:
    """(forecast units, realised extension in box units) for every past day with full data."""
    from zoneinfo import ZoneInfo
    ny = ZoneInfo("America/New_York")
    days = _ny_days(bars30)
    keys = sorted(days)
    out = []
    for i in range(15, len(keys)):
        d, prev = keys[i], keys[i - 1]
        box = [b for b in days[prev] if b["t"].astimezone(ny).hour >= ASIA_START_H]
        sess = [b for b in days[d] if b["t"].astimezone(ny).hour < SESSION_END_H]
        if len(box) < 6 or len(sess) < 10:
            continue
        bh, bl = max(b["high"] for b in box), min(b["low"] for b in box)
        if bh <= bl:
            continue
        atr = sum(max(b["high"] for b in days[k]) - min(b["low"] for b in days[k]) for k in keys[i - 14:i]) / 14
        ext = max(max(b["high"] for b in sess) - bh, bl - min(b["low"] for b in sess)) / (bh - bl)
        out.append((atr / (bh - bl), ext))
    return out


def asian_projection(bars30: List[Dict], now=None) -> Optional[Dict]:
    """Today's Asian box, today's forecast bucket and the historical odds of each SD reach."""
    import datetime as _dt
    from zoneinfo import ZoneInfo
    ny = ZoneInfo("America/New_York")
    now = (now or _dt.datetime.now(_dt.timezone.utc)).astimezone(ny)
    days = _ny_days(bars30)
    keys = sorted(days)
    hist = asian_history([b for b in bars30 if b["t"].astimezone(ny).date() < now.date()])
    if len(hist) < 30 or len(keys) < 16:
        return None
    today = now.date() if now.hour < ASIA_START_H else now.date() + _dt.timedelta(days=1)
    prev = max((k for k in keys if k < today), default=None)
    box = [b for b in days.get(prev, []) if b["t"].astimezone(ny).hour >= ASIA_START_H] if prev else []
    if len(box) < 6:
        return None
    bh, bl = max(b["high"] for b in box), min(b["low"] for b in box)
    past = [k for k in keys if k <= prev][-15:-1]
    if len(past) < 14 or bh <= bl:
        return None
    atr = sum(max(b["high"] for b in days[k]) - min(b["low"] for b in days[k]) for k in past) / 14
    units = atr / (bh - bl)
    us = sorted(u for u, _ in hist)
    t1, t2 = us[len(us) // 3], us[2 * len(us) // 3]
    bucket = "small" if units < t1 else "large" if units >= t2 else "mid"
    same = [e for u, e in hist if (u < t1 if bucket == "small" else u >= t2 if bucket == "large" else t1 <= u < t2)]
    odds = {k: round(100 * sum(1 for e in same if e >= k) / len(same)) for k in SD_LEVELS}
    r = bh - bl
    return {"day": today.isoformat(), "box": [bl, bh], "forecast_units": round(units, 1), "bucket": bucket,
            "odds": odds, "n": len(same), "days": len(hist),
            "levels": {k: [round(bh + k * r, 5), round(bl - k * r, 5)] for k in SD_LEVELS}}


_asia_cache: Dict[str, Tuple[float, Optional[Dict]]] = {}


async def asia_for(symbol: str) -> Optional[Dict]:
    """Cached 30 min; NOT used by the council gate (it loads 30-min bars)."""
    sym = symbol.upper().replace("/", "").split(".")[0]
    hit = _asia_cache.get(sym)
    if hit and time.time() - hit[0] < 1800:
        return hit[1]
    try:
        from services.gold_weekly_swing import _bars30
        a = asian_projection(await _bars30(2000, sym))
    except Exception:
        a = None
    _asia_cache[sym] = (time.time(), a)
    return a


def asia_text(a: Optional[Dict]) -> str:
    if not a:
        return "🌏 Asian range: not enough 30-min history yet"
    lv = a["levels"]
    return (f"🌏 Asian box {fmt(a['box'][0])}–{fmt(a['box'][1])} · today's forecast {a['bucket'].upper()} "
            f"({a['forecast_units']}× the box)\n   odds of reaching (from {a['n']} similar days): "
            + " · ".join(f"±{k} SD {a['odds'][k]}% ({fmt(lv[k][0])}/{fmt(lv[k][1])})" for k in SD_LEVELS))
