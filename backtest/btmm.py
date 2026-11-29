"""BTMM v2.2 replay — the EA's signal logic (mt5_bridge/WildChance_PropEA_v4.mq5) in Python,
so the dashboard's setups can be backtested on years of bars instead of trusted from the
on-chart "STATS M/W" counter.

Ported 1:1 from the EA (same defaults):
  levels      EMA 13/50/200/800 stack → LEVEL 1-3 UP/DOWN
  M / W       last two 5-bar pivots ≤ 40 bars apart, equal within 0.6 ATR, a ≥ 0.3 ATR middle;
              location HOD/LOD/PDH/PDL within 0.35 ATR; quality score 0-10 (≥ 6 to signal)
  ID50        EMA13 × EMA50 cross → first retest of EMA50 (0.25 ATR) that closes away
  hunts       pivot sweep-and-close-back · Asia H/L and PDH/PDL taken today
  filters     chop (|EMA13−EMA800| < 1.2 ATR or ADX < 20) · London/NY only (08-21 GMT) ·
              ADR used ≤ 80 % · M/W need a location or a recent hunt · ID50 not against the
              session bias · SL ≤ 4 ATR · lunar (new→full BUY only, full→new SELL only)
  trade       entry at the signal bar's close · SL beyond the pattern extreme (ID50: last 5
              bars) + 0.3 ATR, at least 1 ATR · TP 1R / 1.8R / 3R, a third each, BE after TP1 ·
              time exit 300 bars · one attempt per setup key · one trade at a time

Not replayable here (live only): the app/council gate, news windows, spread, HTF Bollinger
confluence (+2 score, approximated from the same bars), correlated-cluster limit.
Bars: dicts {t (UTC datetime), o, h, l, c}, oldest first, ONE timeframe (the chart's).
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Dict, List, Optional

P = {"ema": (13, 50, 200, 800), "lb": 5, "max_between": 40, "eq_atr": 0.6, "min_q": 6, "min_levels": 1,
     "hunt_mult": 5, "confirm_lb": 3, "loc_atr": 0.35, "id50_atr": 0.25, "adr_days": 20, "max_adr": 80.0,
     "sl_buf": 0.3, "min_sl": 1.0, "max_sl": 4.0, "tps": (1.0, 1.8, 3.0), "max_bars": 300,
     "min_adx": 20.0, "lunar": True, "session": True, "require_loc": True, "bias_align": True,
     "trade_id50": True, "bb": True, "cost_r": 0.03}
SYNODIC = 29.530588853
NEW_MOON = dt.datetime(2000, 1, 6, 18, 14, tzinfo=dt.timezone.utc)


def ema(xs: List[float], n: int) -> List[float]:
    k, out, e = 2 / (n + 1), [], xs[0]
    for x in xs:
        e = x * k + e * (1 - k)
        out.append(e)
    return out


def atr_sma(b: List[Dict], n: int = 14) -> List[float]:
    """MT5 iATR: simple average of true range."""
    tr = [b[0]["h"] - b[0]["l"]] + [max(b[i]["h"] - b[i]["l"], abs(b[i]["h"] - b[i - 1]["c"]),
                                         abs(b[i]["l"] - b[i - 1]["c"])) for i in range(1, len(b))]
    out, s = [], 0.0
    for i, x in enumerate(tr):
        s += x - (tr[i - n] if i >= n else 0)
        out.append(s / min(i + 1, n))
    return out


def adx(b: List[Dict], n: int = 14) -> List[float]:
    """Wilder ADX."""
    out = [0.0] * len(b)
    if len(b) < 2 * n + 2:
        return out
    tr_s = pdm_s = ndm_s = 0.0
    dx_hist: List[float] = []
    a = 0.0
    for i in range(1, len(b)):
        up, dn = b[i]["h"] - b[i - 1]["h"], b[i - 1]["l"] - b[i]["l"]
        pdm, ndm = (up if up > dn and up > 0 else 0.0), (dn if dn > up and dn > 0 else 0.0)
        tr = max(b[i]["h"] - b[i]["l"], abs(b[i]["h"] - b[i - 1]["c"]), abs(b[i]["l"] - b[i - 1]["c"]))
        if i <= n:
            tr_s += tr; pdm_s += pdm; ndm_s += ndm
            continue
        tr_s, pdm_s, ndm_s = tr_s - tr_s / n + tr, pdm_s - pdm_s / n + pdm, ndm_s - ndm_s / n + ndm
        pdi, ndi = (100 * pdm_s / tr_s if tr_s else 0), (100 * ndm_s / tr_s if tr_s else 0)
        dx = 100 * abs(pdi - ndi) / (pdi + ndi) if pdi + ndi else 0
        if len(dx_hist) < n:
            dx_hist.append(dx)
            a = sum(dx_hist) / len(dx_hist)
        else:
            a = (a * (n - 1) + dx) / n
        out[i] = a
    return out


def lunar_dir(t: dt.datetime) -> int:
    """+1 new→full (BUY only), −1 full→new (SELL only)."""
    age = ((t - NEW_MOON).total_seconds() / 86400) % SYNODIC
    return 1 if age < SYNODIC / 2 else -1


def _in(h: int, s: int, e: int) -> bool:
    return s <= h < e if s <= e else (h >= s or h < e)


def _pivot_hi(h, i, lb, total):
    if i - lb < 0 or i + lb >= total:
        return False
    return all(h[i - k] < h[i] and h[i + k] < h[i] for k in range(1, lb + 1))


def _pivot_lo(lo, i, lb, total):
    if i - lb < 0 or i + lb >= total:
        return False
    return all(lo[i - k] > lo[i] and lo[i + k] > lo[i] for k in range(1, lb + 1))


def _bb_z(closes: List[float], n: int = 20) -> Optional[float]:
    if len(closes) < n:
        return None
    w = closes[-n:]
    m = sum(w) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in w) / n)
    return (closes[-1] - m) / sd if sd else None


def signals(bars: List[Dict], p: Dict = P) -> List[Dict]:
    """Every setup the EA would act on (before its execution gates), bar by bar, no lookahead:
    a pivot at i is only known at bar i + lb; everything else uses bars ≤ n."""
    n_all = len(bars)
    h = [b["h"] for b in bars]; lo = [b["l"] for b in bars]; c = [b["c"] for b in bars]
    f, s, m, lg = (ema(c, k) for k in p["ema"])
    at = atr_sma(bars)
    ax = adx(bars)
    days = [b["t"].date() for b in bars]
    lb = p["lb"]
    # daily H/L for ADR and PDH/PDL (UTC days), HTF closes for Bollinger
    dhl: Dict[dt.date, List[float]] = {}
    for b in bars:
        x = dhl.setdefault(b["t"].date(), [b["h"], b["l"]])
        x[0], x[1] = max(x[0], b["h"]), min(x[1], b["l"])
    dkeys = sorted(dhl)
    didx = {d: i for i, d in enumerate(dkeys)}
    h4_keys: List[int] = []; h4_c: List[float] = []
    d1_keys: List[dt.date] = []; d1_c: List[float] = []
    out: List[Dict] = []
    id50_watch, last_high_hunt, last_low_hunt = 0, -10 ** 9, -10 ** 9
    hunts = {"day": None, "asiaH": False, "asiaL": False, "pdh": False, "pdl": False}
    for n in range(max(p["ema"][-1] + 5, 60), n_all):
        b = bars[n]
        a = at[n] or 1e-9
        day = days[n]
        k4 = int(b["t"].timestamp()) // 14400
        if h4_keys and h4_keys[-1] == k4:
            h4_c[-1] = c[n]
        else:
            h4_keys.append(k4); h4_c.append(c[n])
        if d1_keys and d1_keys[-1] == day:
            d1_c[-1] = c[n]
        else:
            d1_keys.append(day); d1_c.append(c[n])
        # levels
        bull3, bear3 = f[n] > s[n] > m[n] > lg[n], f[n] < s[n] < m[n] < lg[n]
        bull2, bear2 = f[n] > s[n] > m[n], f[n] < s[n] < m[n]
        level, cyc = ((3, 1) if bull3 else (3, -1) if bear3 else (2, 1) if bull2 else (2, -1) if bear2
                      else (1, 1) if f[n] > s[n] else (1, -1) if f[n] < s[n] else (0, 0))
        chop = abs(f[n] - lg[n]) < a * 1.2 or ax[n] < p["min_adx"]
        hr = b["t"].hour
        in_asia, in_lon, in_ny = _in(hr, 0, 8), _in(hr, 8, 13), _in(hr, 13, 21)
        # session bias: prior session range today
        rs, re_ = (8, 13) if in_ny else (0, 8) if in_lon else (13, 21)
        psh, psl, k = None, None, n - 1
        while k >= 0 and days[k] == day:
            if _in(bars[k]["t"].hour, rs, re_):
                psh = h[k] if psh is None else max(psh, h[k])
                psl = lo[k] if psl is None else min(psl, lo[k])
            k -= 1
        bias = 1 if psh is not None and c[n] > psh else -1 if psl is not None and c[n] < psl else 0
        # last confirmed pivots and hunts
        lph = lpl = -1
        for i in range(n - lb, lb, -1):
            if lph < 0 and _pivot_hi(h, i, lb, n + 1):
                lph = i
            if lpl < 0 and _pivot_lo(lo, i, lb, n + 1):
                lpl = i
            if lph >= 0 and lpl >= 0:
                break
        hh = lph >= 0 and h[n] > h[lph] and c[n] < h[lph] and not (n - 1 > lph and h[n - 1] > h[lph])
        lh = lpl >= 0 and lo[n] < lo[lpl] and c[n] > lo[lpl] and not (n - 1 > lpl and lo[n - 1] < lo[lpl])
        if hh:
            last_high_hunt = n
        if lh:
            last_low_hunt = n
        # day levels
        th, tl = dhl_today(bars, n, day)
        di = didx[day]
        pdh, pdl = (dhl[dkeys[di - 1]] if di > 0 else (None, None))
        if hunts["day"] != day:
            hunts.update(day=day, asiaH=False, asiaL=False, pdh=False, pdl=False)
        if not in_asia:
            ah, al = asia_range(bars, n, day)
            if ah is not None:
                hunts["asiaH"] |= h[n] > ah
                hunts["asiaL"] |= lo[n] < al
        if pdh is not None:
            hunts["pdh"] |= h[n] > pdh
            hunts["pdl"] |= lo[n] < pdl
        # Bollinger HTF (H4 + D1 from these bars)
        bb_sell = bb_buy = False
        if p["bb"]:
            zs = [_bb_z(h4_c[-20:]), _bb_z(d1_c[-20:])]
            bb_sell = any(z is not None and z >= 1 for z in zs)
            bb_buy = any(z is not None and z <= -1 for z in zs)
        # M / W scan
        best = None
        tol = p["eq_atr"] * a
        for kind in ("M", "W"):
            p2 = p1 = -1
            for i in range(n - lb, lb, -1):
                if (_pivot_hi(h, i, lb, n + 1) if kind == "M" else _pivot_lo(lo, i, lb, n + 1)):
                    if p2 < 0:
                        p2 = i
                    elif p2 - i <= p["max_between"]:
                        p1 = i
                        break
                    else:
                        break
            if p2 < 0 or p1 < 0:
                continue
            arr = h if kind == "M" else lo
            if abs(arr[p2] - arr[p1]) > tol:
                continue
            if kind == "M":
                mid = min(lo[p1 + 1:p2]) if p2 > p1 + 1 else None
                if mid is None or min(h[p1], h[p2]) - mid <= 0.3 * a:
                    continue
                loc = ("HOD" if th is not None and abs(h[p2] - th) <= p["loc_atr"] * a else
                       "PDH" if pdh is not None and abs(h[p2] - pdh) <= p["loc_atr"] * a else None)
            else:
                mid = max(h[p1 + 1:p2]) if p2 > p1 + 1 else None
                if mid is None or mid - max(lo[p1], lo[p2]) <= 0.3 * a:
                    continue
                loc = ("LOD" if tl is not None and abs(lo[p2] - tl) <= p["loc_atr"] * a else
                       "PDL" if pdl is not None and abs(lo[p2] - pdl) <= p["loc_atr"] * a else None)
            is_w = kind == "W"
            sc = 1
            if (is_w and cyc < 0) or (not is_w and cyc > 0):
                sc += min(level, 3)
            if loc:
                sc += 2
            if (lh if is_w else hh) and n - p2 <= p["hunt_mult"] * 2:
                sc += 2
            if (bb_buy if is_w else bb_sell):
                sc += 2
            for i in range(n, max(n - p["confirm_lb"], 0), -1):
                if (is_w and c[i] > c[i - 1]) or (not is_w and c[i] < c[i - 1]):
                    sc += 1
                    break
            if (is_w and c[n] > c[n - 1]) or (not is_w and c[n] < c[n - 1]):
                sc += 1
            sc = min(sc, 10)
            if best is None or sc >= best["q"]:            # EA: W replaces M on an equal or better score
                ext = max(h[p1], h[p2]) if kind == "M" else min(lo[p1], lo[p2])
                best = {"kind": kind, "q": sc, "loc": loc, "ext": ext, "key": f"{kind}{p2}"}
        # ID50
        id50 = None
        if f[n - 1] <= s[n - 1] and f[n] > s[n]:
            id50_watch = 1
        if f[n - 1] >= s[n - 1] and f[n] < s[n]:
            id50_watch = -1
        t50 = p["id50_atr"] * a
        if id50_watch == 1 and s[n] - t50 * 3 <= lo[n] <= s[n] + t50 and c[n] > s[n] and c[n] > c[n - 1]:
            id50, id50_watch = 1, 0
        elif id50_watch == -1 and s[n] - t50 <= h[n] <= s[n] + t50 * 3 and c[n] < s[n] and c[n] < c[n - 1]:
            id50, id50_watch = -1, 0
        # ADR
        prev = dkeys[max(0, di - p["adr_days"]):di]
        adr = sum(dhl[d][0] - dhl[d][1] for d in prev) / len(prev) if prev else None
        adr_used = 100 * (th - tl) / adr if adr else 0.0
        sig = None
        if best and best["q"] >= p["min_q"] and level >= p["min_levels"]:   # "@ N/A" still signals (EA)
            sig = {"setup": best["kind"], "side": 1 if best["kind"] == "W" else -1, "q": best["q"],
                   "loc": best["loc"], "ext": best["ext"], "key": best["key"]}
        elif id50:
            ext = min(lo[n - 4:n + 1]) if id50 > 0 else max(h[n - 4:n + 1])
            sig = {"setup": "ID50", "side": id50, "q": None, "loc": None, "ext": ext, "key": f"I{n}"}
        if not sig:
            continue
        side = sig["side"]
        recent_hunt = ((n - last_low_hunt <= p["hunt_mult"] * 3) or hunts["asiaL"] or hunts["pdl"]) if side > 0 else \
                      ((n - last_high_hunt <= p["hunt_mult"] * 3) or hunts["asiaH"] or hunts["pdh"])
        entry = c[n]
        sl = sig["ext"] - side * p["sl_buf"] * a
        risk = side * (entry - sl)
        if risk <= 0 or risk < p["min_sl"] * a:
            risk = p["min_sl"] * a
            sl = entry - side * risk
        why = None
        if chop:
            why = "chop"
        elif p["session"] and not (in_lon or in_ny):
            why = "session"
        elif p["max_adr"] and adr_used > p["max_adr"]:
            why = "adr"
        elif p["lunar"] and lunar_dir(b["t"]) != side:
            why = "lunar"
        elif sig["setup"] != "ID50" and p["require_loc"] and not sig["loc"] and not recent_hunt:
            why = "no sweep/location"
        elif sig["setup"] == "ID50" and not p["trade_id50"]:
            why = "id50 off"
        elif sig["setup"] == "ID50" and p["bias_align"] and bias == -side:
            why = "against session bias"
        elif p["max_sl"] and risk > p["max_sl"] * a:
            why = "sl too wide"
        out.append({**sig, "i": n, "t": b["t"], "entry": entry, "sl": sl, "risk": risk, "atr": a,
                    "level": level, "cycle": cyc, "blocked": why})
    return out


def dhl_today(bars: List[Dict], n: int, day: dt.date):
    hh, ll, k = None, None, n
    while k >= 0 and bars[k]["t"].date() == day:
        hh = bars[k]["h"] if hh is None else max(hh, bars[k]["h"])
        ll = bars[k]["l"] if ll is None else min(ll, bars[k]["l"])
        k -= 1
    return hh, ll


def asia_range(bars: List[Dict], n: int, day: dt.date):
    hh = ll = None
    for k in range(n, max(-1, n - 60), -1):
        t = bars[k]["t"]
        if t.date() != day:
            break
        if _in(t.hour, 0, 8):
            hh = bars[k]["h"] if hh is None else max(hh, bars[k]["h"])
            ll = bars[k]["l"] if ll is None else min(ll, bars[k]["l"])
    return hh, ll


def simulate(bars: List[Dict], sigs: List[Dict], p: Dict = P) -> List[Dict]:
    """One trade at a time, one attempt per setup key; thirds at TP1/2/3, BE after TP1,
    stop before targets on an ambiguous bar (conservative), time exit."""
    trades, busy_until, seen = [], -1, set()
    for sg in sigs:
        if sg["key"] in seen:
            continue
        seen.add(sg["key"])
        if sg["blocked"] or sg["i"] <= busy_until:
            continue
        side, e, risk = sg["side"], sg["entry"], sg["risk"]
        stop = sg["sl"]
        tps = [e + side * r * risk for r in p["tps"]]
        left, got, hit = 1.0, 0.0, 0
        j = sg["i"]
        for j in range(sg["i"] + 1, min(len(bars), sg["i"] + 1 + p["max_bars"])):
            b = bars[j]
            if (b["l"] <= stop) if side > 0 else (b["h"] >= stop):
                got += left * side * (stop - e) / risk
                left = 0
                break
            while hit < 3 and ((b["h"] >= tps[hit]) if side > 0 else (b["l"] <= tps[hit])):
                got += p["tps"][hit] / 3
                left -= 1 / 3
                hit += 1
                if hit == 1:
                    stop = e
            if hit == 3:
                left = 0
                break
        if left > 1e-9:
            got += left * side * (bars[j]["c"] - e) / risk
        trades.append({"t": sg["t"], "setup": sg["setup"], "side": side, "r": got - p["cost_r"], "tp_hit": hit,
                       "q": sg["q"], "loc": sg["loc"], "level": sg["level"]})
        busy_until = j
    return trades


def summary(trades: List[Dict]) -> Dict:
    if not trades:
        return {"n": 0}
    r = [t["r"] for t in trades]
    w = [x for x in r if x > 0.05]
    l = [x for x in r if x < -0.05]
    gp, gl = sum(x for x in r if x > 0), -sum(x for x in r if x < 0)
    eq = pk = dd = 0.0
    for x in r:
        eq += x
        pk = max(pk, eq)
        dd = max(dd, pk - eq)
    return {"n": len(r), "win": len(w), "loss": len(l), "be": len(r) - len(w) - len(l),
            "win_pct": round(100 * len(w) / len(r)), "avg_r": round(sum(r) / len(r), 3),
            "total_r": round(sum(r), 1), "pf": round(gp / gl, 2) if gl else None, "max_dd_r": round(dd, 1)}
