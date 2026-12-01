"""Backtest 3: layered weekly setups — Monday range × quarterly box × yearly box, with a trend bias from
the Elliott reader (services/elliott.py), a Markov chain on weekly states, and the COT watch.

usage: python -I scripts/layered_weekly_backtest.py REPO_ROOT PRICE_DIR   (prices: scripts/cot_extremes_fetch.py)

Every week, at Monday's close (point-in-time — only data up to that Monday is used):
  bias E  Elliott read (W1 + D1) on daily bars up to Monday            → +1 / −1 / 0
  bias M  Markov chain: weekly states up / flat / down (±0.5 weekly ATR), transition matrix from the
          previous 156 weeks; direction = sign(P(up next) − P(down next)) when the gap ≥ 0.10
  bias C  COT watch active: a COT event (first-week 3-yr extreme + outside the yearly box) in the last 8 weeks
Location layers for direction s (discount for longs, premium for shorts):
  Y  yearly CBDR box (Q1 body; before April the previous year's)
  Q  quarterly box = the body of the quarter's FIRST monthly candle (Jan / Apr / Jul / Oct); usable once that
     month has closed — in a quarter's first month the previous quarter's box is used
  discount = position ≤ 0.5 of the box, premium = ≥ 0.5 (beyond the box = extension, still counts)
Trade (layer 1 = Monday range): enter on the break of Monday's extreme in direction s, stop at the other
side of Monday (1R = Monday's range), target T, exit Friday close otherwise; a day touching stop and
target counts as a loss. T68 = the reach beyond the break that 68.2 % of 2006–2017 qualifying breaks
achieved (fixed in-sample, then applied to 2018–2026). Also a fixed 1-range target.
Weeks with a flat / bad Monday bar (range < 30 % of the 20-day average) are dropped.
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
sys.path.insert(0, ROOT)
from services import elliott  # noqa: E402

INVERT = {"JPY", "CHF", "CAD"}
FOCUS = {"JPY", "CL", "CAD", "NZD", "XAG"}            # named BEFORE the forward test (owner, 2 Dec 2026)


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


def body_box(bars):
    if not bars:
        return None
    lo = min(min(b[1], b[4]) for b in bars)
    hi = max(max(b[1], b[4]) for b in bars)
    return (lo, hi - lo) if hi > lo else None


def yearly_box(px_by_year, day):
    yr = day.year if day.month > 3 else day.year - 1
    q1 = [b for b in px_by_year.get(yr, []) if b[0].month <= 3]
    return body_box(q1) if len(q1) >= 40 else None


def quarter_box(px_by_month, day):
    """Body of the quarter's first monthly candle (open of its first day → close of its last)."""
    qm = 3 * ((day.month - 1) // 3) + 1                      # Jan / Apr / Jul / Oct
    y, m = day.year, qm
    if day.month == qm:                                      # that month is still open → previous quarter
        m, y = (qm - 3, y) if qm > 1 else (10, y - 1)
    bars = px_by_month.get((y, m), [])
    if len(bars) < 15:
        return None
    o, c = bars[0][1], bars[-1][4]
    lo, hi = min(o, c), max(o, c)
    return (lo, hi - lo) if hi > lo else None


def markov_dir(weekly_closes, weekly_atr, look=156, gap=0.10):
    """Markov chain over weekly states (−1 / 0 / +1); direction of the more likely next move."""
    if len(weekly_closes) < look + 2 or not weekly_atr:
        return 0
    st = []
    for a, b in zip(weekly_closes[-look - 1:-1], weekly_closes[-look:]):
        r = b - a
        st.append(1 if r > 0.5 * weekly_atr else -1 if r < -0.5 * weekly_atr else 0)
    cnt = defaultdict(lambda: defaultdict(int))
    for a, b in zip(st[:-1], st[1:]):
        cnt[a][b] += 1
    row = cnt[st[-1]]
    n = sum(row.values())
    if n < 10:
        return 0
    d = (row[1] - row[-1]) / n
    return 1 if d >= gap else -1 if d <= -gap else 0


def trade(side, mon, rest, k):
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
        if (b[3] <= stop) if side > 0 else (b[2] >= stop):
            return -1.0
        if (b[2] >= tgt) if side > 0 else (b[3] <= tgt):
            return float(k)
    if not live:
        return None
    return side * (rest[-1][4] - entry) / R


def reach_after_break(side, mon, rest):
    hi, lo = mon[2], mon[3]
    R = hi - lo
    broke = any((b[2] > hi) if side > 0 else (b[3] < lo) for b in rest)
    if not broke:
        return None
    ext = (max(b[2] for b in rest) - hi) if side > 0 else (lo - min(b[3] for b in rest))
    return ext / R


WEEKS = []
cot = cot_rows()
for m, rows in cot.items():
    px = load_px(m)
    days = [b[0] for b in px]
    by_year, by_month = defaultdict(list), defaultdict(list)
    for b in px:
        by_year[b[0].year].append(b)
        by_month[(b[0].year, b[0].month)].append(b)
    idx = spec_index(rows)
    # COT events (first week into an extreme + outside the yearly box), available from the Friday release
    events = []
    for k, r in enumerate(rows):
        v, p = idx[k], idx[k - 1] if k else None
        if v is None or p is None:
            continue
        s = -1 if v >= 90 else 1 if v <= 10 else 0
        if not s or not ((s < 0 and p < 90) or (s > 0 and p > 10)):
            continue
        rel = dt.date.fromisoformat(r["date"]) + dt.timedelta(days=3)
        i = bisect.bisect_left(days, rel)
        if i >= len(px):
            continue
        yb = yearly_box(by_year, px[i][0])
        if not yb:
            continue
        pos = (px[i][4] - yb[0]) / yb[1]
        if (s > 0 and pos <= 0) or (s < 0 and pos >= 1):
            events.append((rel, s))
    # weekly closes for the Markov chain
    wk_close, wk_date = [], []
    for b in px:
        if wk_date and b[0].isocalendar()[:2] == wk_date[-1].isocalendar()[:2]:
            wk_close[-1], wk_date[-1] = b[4], b[0]
        else:
            wk_close.append(b[4])
            wk_date.append(b[0])
    for i, mon in enumerate(px):
        if mon[0].weekday() != 0 or i < 260:
            continue
        rest = [b for b in px[i + 1:i + 5] if b[0] < mon[0] + dt.timedelta(days=5)]
        if len(rest) < 3:
            continue
        R = mon[2] - mon[3]
        prior = [x[2] - x[3] for x in px[i - 20:i] if x[2] > x[3]]
        if R <= 0 or len(prior) < 10 or R < 0.3 * stt.mean(prior):
            continue
        hist = px[max(0, i - 600):i + 1]
        bars = [{"d": b[0].isoformat(), "open": b[1], "high": b[2], "low": b[3], "close": b[4]} for b in hist]
        try:
            e = elliott.read(bars).get("bias", 0) or 0
        except Exception:
            e = 0
        j = bisect.bisect_right(wk_date, mon[0] - dt.timedelta(days=1))          # completed weeks only
        wc = wk_close[:j]
        watr = stt.mean(abs(a - b) for a, b in zip(wc[-53:-1], wc[-52:])) if len(wc) > 53 else None
        mk = markov_dir(wc, watr)
        c = 0
        for rel, s in events:
            if rel <= mon[0] < rel + dt.timedelta(days=56):
                c = s
        yb, qb = yearly_box(by_year, mon[0]), quarter_box(by_month, mon[0])
        WEEKS.append({"m": m, "date": mon[0], "mon": mon, "rest": rest, "E": e, "M": mk, "C": c,
                      "ypos": (mon[4] - yb[0]) / yb[1] if yb else None,
                      "qpos": (mon[4] - qb[0]) / qb[1] if qb else None})


def located(w, s, layer):
    def ok(pos):
        return pos is not None and (pos <= 0.5 if s > 0 else pos >= 0.5)
    if layer == "none":
        return True
    if layer == "Y":
        return ok(w["ypos"])
    if layer == "Q":
        return ok(w["qpos"])
    return ok(w["ypos"]) and ok(w["qpos"])


def bias(w, b):
    if b == "E+M":
        return w["E"] if w["E"] and w["E"] == w["M"] else 0
    if b == "E+C":
        return w["E"] if w["E"] and w["E"] == w["C"] else 0
    return w[b]


def select(b, layer, focus=False, period=None):
    out = []
    for w in WEEKS:
        if focus and w["m"] not in FOCUS:
            continue
        if period and not (period[0] <= w["date"].year <= period[1]):
            continue
        s = bias(w, b)
        if s and located(w, s, layer):
            out.append((w, s))
    return out


def stats(rs):
    rs = [x for x in rs if x is not None]
    if len(rs) < 15:
        return None
    sd = stt.stdev(rs)
    return {"n": len(rs), "avgR": round(stt.mean(rs), 3), "win%": round(100 * sum(x > 0 for x in rs) / len(rs)),
            "t": round(stt.mean(rs) / (sd / math.sqrt(len(rs))), 2) if sd else 0.0}


BIASES = ["E", "M", "C", "E+M", "E+C"]
LAYERS = ["none", "Y", "Q", "Y+Q"]
rows_out = []
for focus in (False, True):
    for b in BIASES:
        for layer in LAYERS:
            ins = select(b, layer, focus, (2006, 2017))
            reaches = sorted(x for x in (reach_after_break(s, w["mon"], w["rest"]) for w, s in ins) if x is not None)
            if len(reaches) < 30:
                continue
            t68 = round(reaches[int(len(reaches) * 0.318)], 2)      # reached by 68.2 % of in-sample breaks
            row = {"set": "focus-5" if focus else "all-10", "bias": b, "layers": layer, "T68": t68}
            for name, per in (("IS", (2006, 2017)), ("OOS", (2018, 2026))):
                sel = select(b, layer, focus, per)
                row[f"{name}_T68"] = stats([trade(s, w["mon"], w["rest"], t68) for w, s in sel])
                row[f"{name}_1R"] = stats([trade(s, w["mon"], w["rest"], 1.0) for w, s in sel])
            rows_out.append(row)
base = {}
for name, per in (("IS", (2006, 2017)), ("OOS", (2018, 2026))):
    sel = [w for w in WEEKS if per[0] <= w["date"].year <= per[1]]
    base[name] = {"long_1R": stats([trade(1, w["mon"], w["rest"], 1.0) for w in sel]),
                  "short_1R": stats([trade(-1, w["mon"], w["rest"], 1.0) for w in sel])}
n_var = len(rows_out) * 2
from statistics import NormalDist  # noqa: E402
print(json.dumps({"weeks": len(WEEKS), "variants": n_var,
                  "t_needed": round(NormalDist().inv_cdf(1 - 0.025 / max(1, n_var)), 2),
                  "coverage": {k: sum(1 for w in WEEKS if w[k]) for k in ("E", "M", "C")},
                  "baseline": base, "rows": rows_out}, indent=1, default=str))
