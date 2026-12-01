"""Backtest 4: COT direction, entered on a pullback into the quarterly box (pre-registered 2 Dec 2026).

usage: python -I scripts/quarterly_pullback_backtest.py REPO_ROOT PRICE_DIR   (prices: scripts/cot_extremes_fetch.py)

Rules fixed BEFORE running (docs/research/QUARTERLY_PULLBACK.md):
  event      COT watch event: speculators enter a 3-yr extreme (≤10 / ≥90) for the first week AND price is
             outside the yearly Q1 box on the contrarian side; direction = fade the crowd; known Friday close.
  box        quarterly box = body of the quarter's first monthly candle (Jan/Apr/Jul/Oct), the one in force at
             the event (in a quarter's first month: the previous quarter's), frozen for the trade.
  entry      PULLBACK: long → buy limit at the box high if price is above the box, else at the event close
             (already in / below the box = in the zone); short mirrored. The limit lives until the 8-week
             window ends; unfilled = no trade.
             MARKET (comparison): enter at the event close, same stop.
  stop       below the zone: long → min(entry, box low) − 1 × ATR20 (daily); short mirrored.  1R = entry − stop.
  exit       a) 8 weeks after the event (close)  b) target 2R  c) target 3R — stop first if a day touches both.
  sets       all 10 · focus 5 (JPY CL CAD NZD XAG, named before the test) · other 5 (EUR GBP CHF AUD XAU).
"""
import bisect
import csv
import datetime as dt
import gzip
import json
import math
import os
import statistics as stt
import sys
from collections import defaultdict

ROOT, PX = sys.argv[1], sys.argv[2]
INVERT = {"JPY", "CHF", "CAD"}
FOCUS = {"JPY", "CL", "CAD", "NZD", "XAG"}
HOLD = 56


def load_px(m):
    rows = json.load(open(os.path.join(PX, m + ".json")))
    d = [(dt.datetime.fromtimestamp(t, dt.timezone.utc).date(), o, h, l, c) for t, o, h, l, c in rows
         if None not in (o, h, l, c)]
    if m in INVERT:
        d = [(x[0], 1 / x[1], 1 / x[3], 1 / x[2], 1 / x[4]) for x in d]
    return d


def cot_rows():
    out = defaultdict(list)
    with gzip.open(os.path.join(ROOT, "data/cot_history.csv.gz"), "rt") as f:
        for r in csv.DictReader(f):
            out[r["market"]].append(r)
    for v in out.values():
        v.sort(key=lambda r: r["date"])
    return out


def spec_index(rows, weeks=156, min_w=52):
    out, hist = [], []
    for r in rows:
        try:
            n = int(r["nc_long"]) - int(r["nc_short"])
        except ValueError:
            n = None
        hist.append(n)
        w = [x for x in hist[-weeks:] if x is not None]
        out.append(None if n is None or len(w) < min_w or max(w) == min(w) else 100 * (n - min(w)) / (max(w) - min(w)))
    return out


def yearly_box(by_year, day):
    yr = day.year if day.month > 3 else day.year - 1
    q1 = [b for b in by_year.get(yr, []) if b[0].month <= 3]
    if len(q1) < 40:
        return None
    lo, hi = min(min(b[1], b[4]) for b in q1), max(max(b[1], b[4]) for b in q1)
    return (lo, hi) if hi > lo else None


def quarter_box(by_month, day):
    qm = 3 * ((day.month - 1) // 3) + 1
    y, m = day.year, qm
    if day.month == qm:
        m, y = (qm - 3, y) if qm > 1 else (10, y - 1)
    bars = by_month.get((y, m), [])
    if len(bars) < 15:
        return None
    o, c = bars[0][1], bars[-1][4]
    return (min(o, c), max(o, c)) if c != o else None


def atr(px, i, n=20):
    trs = [max(px[k][2], px[k - 1][4]) - min(px[k][3], px[k - 1][4]) for k in range(max(1, i - n + 1), i + 1)]
    return sum(trs) / len(trs)


def simulate(px, i0, side, entry_mode, box, a, exit_mode):
    """Returns R or None (not filled). i0 = event bar (release Friday)."""
    ev_close = px[i0][4]
    lo, hi = box
    if entry_mode == "market":
        limit, filled_at = ev_close, i0
    else:
        limit = hi if (side > 0 and ev_close > hi) else lo if (side < 0 and ev_close < lo) else ev_close
        filled_at = i0 if limit == ev_close else None
    end = px[i0][0] + dt.timedelta(days=HOLD)
    j = i0 + 1
    if filled_at is None:
        while j < len(px) and px[j][0] <= end:
            if (side > 0 and px[j][3] <= limit) or (side < 0 and px[j][2] >= limit):
                filled_at = j
                break
            j += 1
        if filled_at is None:
            return None
    entry = limit
    stop = (min(entry, lo) - a) if side > 0 else (max(entry, hi) + a)
    R = abs(entry - stop)
    tgt = {"2R": entry + side * 2 * R, "3R": entry + side * 3 * R}.get(exit_mode)
    k = filled_at + (0 if filled_at == i0 else 0)
    first = True
    while k < len(px) and px[k][0] <= end:
        b = px[k]
        if not (first and filled_at == i0):                     # the fill bar itself: only later bars count
            if (b[3] <= stop) if side > 0 else (b[2] >= stop):
                return -1.0
            if tgt is not None and ((b[2] >= tgt) if side > 0 else (b[3] <= tgt)):
                return float(exit_mode[0])
        first = False
        last = b[4]
        k += 1
    return side * (last - entry) / R


EVENTS = []
cot = cot_rows()
for m, rows in cot.items():
    px = load_px(m)
    days = [b[0] for b in px]
    by_year, by_month = defaultdict(list), defaultdict(list)
    for b in px:
        by_year[b[0].year].append(b)
        by_month[(b[0].year, b[0].month)].append(b)
    idx = spec_index(rows)
    for k, r in enumerate(rows):
        v, p = idx[k], idx[k - 1] if k else None
        if v is None or p is None:
            continue
        s = -1 if v >= 90 else 1 if v <= 10 else 0
        if not s or not ((s < 0 and p < 90) or (s > 0 and p > 10)):
            continue
        rel = dt.date.fromisoformat(r["date"]) + dt.timedelta(days=3)
        i = bisect.bisect_left(days, rel)
        if i >= len(px) or i < 25 or (px[i][0] - rel).days > 4:
            continue
        yb = yearly_box(by_year, px[i][0])
        qb = quarter_box(by_month, px[i][0])
        if not yb or not qb:
            continue
        pos = (px[i][4] - yb[0]) / (yb[1] - yb[0])
        if not ((s > 0 and pos <= 0) or (s < 0 and pos >= 1)):
            continue
        EVENTS.append({"m": m, "date": px[i][0], "side": s, "i": i, "px": px, "qb": qb, "atr": atr(px, i),
                       "above_q": px[i][4] > qb[1], "below_q": px[i][4] < qb[0]})


def stats(rs):
    rs = [x for x in rs if x is not None]
    if len(rs) < 8:
        return {"n": len(rs)}
    sd = stt.stdev(rs)
    return {"n": len(rs), "avgR": round(stt.mean(rs), 3), "win%": round(100 * sum(x > 0 for x in rs) / len(rs)),
            "t": round(stt.mean(rs) / (sd / math.sqrt(len(rs))), 2) if sd else 0.0}


SETS = {"all 10": lambda e: True, "focus 5": lambda e: e["m"] in FOCUS, "other 5": lambda e: e["m"] not in FOCUS}
out = []
for set_name, f in SETS.items():
    evs = [e for e in EVENTS if f(e)]
    for entry_mode in ("pullback", "market"):
        for exit_mode in ("8w", "2R", "3R"):
            row = {"set": set_name, "entry": entry_mode, "exit": exit_mode, "events": len(evs)}
            for name, per in (("all", (2006, 2026)), ("IS", (2006, 2017)), ("OOS", (2018, 2026))):
                rs = [simulate(e["px"], e["i"], e["side"], entry_mode, e["qb"], e["atr"], exit_mode)
                      for e in evs if per[0] <= e["date"].year <= per[1]]
                row[name] = stats(rs)
                if name == "all":
                    row["fill%"] = round(100 * sum(r is not None for r in rs) / len(rs)) if rs else None
            out.append(row)
per_market = {}
for m in sorted(cot):
    rs = [simulate(e["px"], e["i"], e["side"], "pullback", e["qb"], e["atr"], "8w") for e in EVENTS if e["m"] == m]
    per_market[m] = stats(rs)
where = {"price above the quarterly box (longs) / below (shorts)": 0, "in or beyond the box": 0}
for e in EVENTS:
    if (e["side"] > 0 and e["above_q"]) or (e["side"] < 0 and e["below_q"]):
        where["price above the quarterly box (longs) / below (shorts)"] += 1
    else:
        where["in or beyond the box"] += 1
from statistics import NormalDist  # noqa: E402
print(json.dumps({"events": len(EVENTS), "variants": 6, "t_needed": round(NormalDist().inv_cdf(1 - 0.025 / 6), 2),
                  "event_location": where, "rows": out, "per_market_pullback_8w": per_market}, indent=1, default=str))
