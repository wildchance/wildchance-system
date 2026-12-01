"""Backtest 2: the Monday range after each COT release, and how far the week runs beyond it.

usage: python -I scripts/cot_monday_range_backtest.py REPO_ROOT PRICE_DIR   (prices: scripts/cot_extremes_fetch.py)

Week = the Monday after the Friday a COT report is published (point-in-time). Monday's high-low is the
week's box (1 unit = Monday's range). For Tue–Fri we measure the extension beyond Monday's high / low in
those units, and simulate a breakout trade: enter on the break of Monday's extreme, stop at the other
side of Monday (risk = 1 unit), target +k units beyond the break, exit Friday close otherwise. A day that
touches both the stop and the target counts as a LOSS (daily bars cannot tell the order).
Weeks whose Monday range is under 30 % of the prior 20-day average range are dropped (bad / flat bars:
Yahoo has hundreds of zero-range Monday bars in silver and gold futures).
Signal = fade the speculators at a COT-index extreme (10/90, 3-year window); filter = price outside the
yearly CBDR (Q1 body) box on the signal side. Baseline = every week, either direction.
"""
import bisect, csv, datetime as dt, gzip, json, math, os, statistics as stt, sys
from collections import defaultdict

ROOT, PX = sys.argv[1], sys.argv[2]
INVERT = {"JPY", "CHF", "CAD"}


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


def q1_box(px, year):
    q1 = [b for b in px if b[0].year == year and b[0].month <= 3]
    if len(q1) < 40:
        return None
    lo = min(min(b[1], b[4]) for b in q1)
    hi = max(max(b[1], b[4]) for b in q1)
    return (lo, hi - lo) if hi > lo else None


def trade(side, mon, rest, k):
    """Breakout of Monday's extreme in ``side`` direction; returns R or None (no break)."""
    hi, lo = mon[2], mon[3]
    R = hi - lo
    entry, stop = (hi, lo) if side > 0 else (lo, hi)
    tgt = entry + side * k * R
    live = False
    for b in rest:
        if not live:
            if (side > 0 and b[2] > hi) or (side < 0 and b[3] < lo):
                live = True
            else:
                continue
        hit_stop = b[3] <= stop if side > 0 else b[2] >= stop
        hit_tgt = b[2] >= tgt if side > 0 else b[3] <= tgt
        if hit_stop:
            return -1.0                                         # includes days touching both: loss
        if hit_tgt:
            return float(k)
    if not live:
        return None
    return side * (rest[-1][4] - entry) / R


WEEKS = []
cot = cot_rows()
for m, rows in cot.items():
    px = load_px(m)
    days = [b[0] for b in px]
    idx = spec_index(rows)
    boxes = {y: q1_box(px, y) for y in range(2005, 2028)}
    for k, r in enumerate(rows):
        rep = dt.date.fromisoformat(r["date"])
        monday = rep + dt.timedelta(days=6)                      # Tue report → Fri release → next Monday
        i = bisect.bisect_left(days, monday)
        if i >= len(px) or px[i][0] != monday:
            continue                                            # Monday holiday: skip the week
        rest = [b for b in px[i + 1:i + 5] if b[0] < monday + dt.timedelta(days=5)]
        if len(rest) < 3:
            continue
        mon = px[i]
        R = mon[2] - mon[3]
        prior = [x[2] - x[3] for x in px[max(0, i - 20):i] if x[2] > x[3]]
        if R <= 0 or len(prior) < 10 or R < 0.3 * stt.mean(prior):
            continue                                            # bad / flat Monday bar (Yahoo futures gaps)
        up = max(b[2] for b in rest) - mon[2]
        dn = mon[3] - min(b[3] for b in rest)
        yr = monday.year if monday.month > 3 else monday.year - 1
        bx = boxes.get(yr)
        pos = (mon[4] - bx[0]) / bx[1] if bx else None
        v = idx[k]
        side = (-1 if v >= 90 else 1 if v <= 10 else 0) if v is not None else 0
        WEEKS.append({"m": m, "date": monday, "R": R, "up": up / R, "dn": dn / R, "side": side, "pos": pos,
                      "mon": mon, "rest": rest,
                      "outside": bool(side and pos is not None and ((side > 0 and pos <= 0) or (side < 0 and pos >= 1)))})


def reach(ws, side_fn, k):
    xs = [(w["up"] if side_fn(w) > 0 else w["dn"]) for w in ws]
    return round(100 * sum(x >= k for x in xs) / len(xs)) if xs else None


def summary(name, ws, side_fn):
    if len(ws) < 10:
        return None
    row = {"set": name, "weeks": len(ws)}
    for k in (0.5, 1, 2):
        row[f"with≥{k}"] = reach(ws, side_fn, k)
        row[f"against≥{k}"] = reach(ws, lambda w: -side_fn(w), k)
    for k in (1, 2):
        rs = [x for x in (trade(side_fn(w), w["mon"], w["rest"], k) for w in ws) if x is not None]
        if rs:
            t = stt.mean(rs) / (stt.stdev(rs) / math.sqrt(len(rs))) if len(rs) > 2 and stt.stdev(rs) else 0
            row[f"bo{k}R"] = {"n": len(rs), "avgR": round(stt.mean(rs), 3), "win%": round(100 * sum(x > 0 for x in rs) / len(rs)),
                              "t": round(t, 2)}
    return row


allw = WEEKS
sig = [w for w in WEEKS if w["side"]]
out = [
    summary("all weeks, up side (baseline)", allw, lambda w: 1),
    summary("all weeks, down side (baseline)", allw, lambda w: -1),
    summary("COT extreme, fade side", sig, lambda w: w["side"]),
    summary("COT extreme, crowd side", sig, lambda w: -w["side"]),
    summary("COT extreme + outside yearly box, fade side", [w for w in sig if w["outside"]], lambda w: w["side"]),
    summary("COT extreme + inside/other side of box, fade side", [w for w in sig if not w["outside"]], lambda w: w["side"]),
    summary("COT extreme + outside yearly box, crowd side", [w for w in sig if w["outside"]], lambda w: -w["side"]),
]
for p in ((2006, 2017), (2018, 2026)):
    out.append(summary(f"COT extreme + outside box, fade side, {p[0]}-{p[1]}",
                       [w for w in sig if w["outside"] and p[0] <= w["date"].year <= p[1]], lambda w: w["side"]))
for m in sorted(cot):
    out.append(summary(f"{m}: extreme + outside, fade side", [w for w in sig if w["outside"] and w["m"] == m], lambda w: w["side"]))
xs = [w["up"] for w in allw] + [w["dn"] for w in allw]
print(json.dumps({"weeks": len(allw), "signal_weeks": len(sig),
                  "median_ext_any_side": round(stt.median(xs), 2),
                  "rows": [r for r in out if r]}, indent=1, default=str))
