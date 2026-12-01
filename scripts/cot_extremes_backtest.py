"""COT extremes backtest, with and without the yearly CBDR (Q1 body box) filter. Point-in-time.
usage: python -I scripts/cot_extremes_backtest.py REPO_ROOT PRICE_DIR   (see docs/research/COT_EXTREMES_CBDR.md)"""
import bisect, csv, datetime as dt, gzip, json, math, os, sys, statistics as stt
from collections import defaultdict

ROOT, PX = sys.argv[1], sys.argv[2]
INVERT = {"JPY", "CHF", "CAD"}                # futures = foreign ccy in USD; Yahoo quotes USD/xxx
COST = {"XAU": 0.0005, "XAG": 0.0008, "CL": 0.0008}   # round trip, fraction; FX 0.0002

def load_cot():
    out = defaultdict(list)
    with gzip.open(os.path.join(ROOT, "data/cot_history.csv.gz"), "rt") as f:
        for r in csv.DictReader(f):
            out[r["market"]].append(r)
    for v in out.values(): v.sort(key=lambda r: r["date"])
    return out

def load_px(m):
    rows = json.load(open(os.path.join(PX, m + ".json")))
    d = [(dt.datetime.utcfromtimestamp(t).date(), o, h, l, c) for t, o, h, l, c in rows if None not in (o, h, l, c)]
    if m in INVERT:
        d = [(x[0], 1 / x[1], 1 / x[3], 1 / x[2], 1 / x[4]) for x in d]
    return d

def net(r, w):
    try: return int(r[w + "_long"]) - int(r[w + "_short"])
    except (ValueError, KeyError): return None

def index_series(rows, w, weeks=156, min_w=52):
    out, hist = [], []
    for r in rows:
        n = net(r, w); hist.append(n)
        win = [x for x in hist[-weeks:] if x is not None]
        if n is None or len(win) < min_w or max(win) == min(win): out.append(None); continue
        out.append(100 * (n - min(win)) / (max(win) - min(win)))
    return out

def q1_box(px, year):
    q1 = [b for b in px if b[0].year == year and b[0].month <= 3]
    if len(q1) < 40: return None
    lo = min(min(b[1], b[4]) for b in q1); hi = max(max(b[1], b[4]) for b in q1)
    return (lo, hi - lo) if hi > lo else None

def atr(px, i, n=20):
    trs = [max(px[k][2], px[k - 1][4]) - min(px[k][3], px[k - 1][4]) for k in range(max(1, i - n + 1), i + 1)]
    return sum(trs) / len(trs)

cot = load_cot()
EVENTS = []   # one row per (market, report): everything needed to evaluate any variant
for m, rows in cot.items():
    px = load_px(m); days = [b[0] for b in px]
    boxes = {y: q1_box(px, y) for y in range(2005, 2028)}
    idx = {w: index_series(rows, w) for w in ("nc", "comm", "lev")}
    for k, r in enumerate(rows):
        rep = dt.date.fromisoformat(r["date"])
        avail = rep + dt.timedelta(days=3)                       # published Friday afternoon
        i = bisect.bisect_left(days, avail)
        if i >= len(px) or (px[i][0] - avail).days > 4: continue
        entry = px[i][4]
        yr = px[i][0].year if px[i][0].month > 3 else px[i][0].year - 1   # this year's box only after Q1 closes
        bx = boxes.get(yr)
        pos = (entry - bx[0]) / bx[1] if bx else None
        fwd = {h: (px[i + 5 * h][4] / entry - 1) if i + 5 * h < len(px) else None for h in (4, 8, 13)}
        vol = atr(px, i) / entry
        EVENTS.append({"m": m, "k": k, "date": px[i][0], "pos": pos, "fwd": fwd, "vol": vol,
                       **{f"i_{w}": idx[w][k] for w in idx},
                       **{f"p_{w}": idx[w][k - 1] if k else None for w in idx}})

# unconditional mean H-week return per market (removes drift: gold up, yen down…)
DRIFT = {(m, h): stt.mean([e["fwd"][h] for e in EVENTS if e["m"] == m and e["fwd"][h] is not None])
         for m in cot for h in (4, 8, 13)}

def side_of(e, who, th, mode):
    v, p = e[f"i_{who}"], e[f"p_{who}"]
    if v is None or p is None: return 0
    hi, lo = v >= 100 - th, v <= th
    first = (hi and p < 100 - th) or (lo and p > th)              # first week into the extreme
    if not first: return 0
    s = (-1 if hi else 1)                                          # contrarian for specs
    if who == "comm": s = -s                                       # follow the hedgers
    return s if mode == "fade" else -s

def cbdr_ok(e, s, flt):
    if flt == "none": return True
    if e["pos"] is None: return False
    if flt == "outside": return e["pos"] <= 0 if s > 0 else e["pos"] >= 1
    if flt == "deep":    return e["pos"] <= -0.5 if s > 0 else e["pos"] >= 1.5
    if flt == "half":    return e["pos"] <= 0.5 if s > 0 else e["pos"] >= 0.5   # discount / premium half

def run(who, th, mode, h, flt, period=None):
    z, raw = [], []
    for e in EVENTS:
        if period and not (period[0] <= e["date"].year <= period[1]): continue
        s = side_of(e, who, th, mode)
        if not s or e["fwd"][h] is None or not cbdr_ok(e, s, flt): continue
        cost = COST.get(e["m"], 0.0002)
        ex = s * (e["fwd"][h] - DRIFT[(e["m"], h)]) - cost           # direction-adjusted, drift-removed, after cost
        raw.append(s * e["fwd"][h] - cost)
        z.append(ex / (e["vol"] * math.sqrt(5 * h)))                 # in units of the expected H-week move
    if len(z) < 8: return None
    t = stt.mean(z) / (stt.stdev(z) / math.sqrt(len(z)))
    return {"n": len(z), "z": round(stt.mean(z), 3), "t": round(t, 2),
            "hit": round(100 * sum(x > 0 for x in raw) / len(raw)), "ret": round(100 * stt.mean(raw), 2)}

VARIANTS = [(w, th, md, h, f) for w in ("nc", "lev", "comm") for th in (5, 10, 20) for md in ("fade", "follow")
            for h in (4, 8, 13) for f in ("none", "half", "outside", "deep")]
res = []
for v in VARIANTS:
    r = run(*v)
    if r: res.append((v, r, run(*v, period=(2006, 2017)), run(*v, period=(2018, 2026))))
N = len(VARIANTS)
from statistics import NormalDist
tcrit = round(NormalDist().inv_cdf(1 - 0.025 / N), 2)
json.dump({"n_variants": N, "tcrit": tcrit, "rows": [[list(v), r, a, b] for v, r, a, b in res]},
          open(os.path.join(PX, "results.json"), "w"), default=str)
print("variants", N, "Bonferroni t", tcrit, "events", len(EVENTS))
res.sort(key=lambda x: -abs(x[1]["t"]))
print("who th mode h filter | n z t hit% ret% | IS(06-17) t | OOS(18-26) n t")
for v, r, a, b in res[:25]:
    print(*v, "|", r["n"], r["z"], r["t"], r["hit"], r["ret"], "|", a and a["t"], "|", b and b["n"], b and b["t"])

print("\nSPEC FADE (contrarian), 10/90, with vs without CBDR")
for h in (4, 8, 13):
    for f in ("none", "half", "outside", "deep"):
        r, a, b = run("nc", 10, "fade", h, f), run("nc", 10, "fade", h, f, (2006, 2017)), run("nc", 10, "fade", h, f, (2018, 2026))
        print(h, f, r, "| IS", a and a["t"], "| OOS", b and (b["n"], b["t"]))
print("\nper market: spec fade 10/90, 8 weeks, none vs outside")
for m in sorted(cot):
    def pm(f):
        z = []
        for e in EVENTS:
            if e["m"] != m: continue
            s = side_of(e, "nc", 10, "fade")
            if not s or e["fwd"][8] is None or not cbdr_ok(e, s, f): continue
            z.append(s * (e["fwd"][8] - DRIFT[(m, 8)]) / (e["vol"] * math.sqrt(40)))
        return (len(z), round(stt.mean(z), 2) if z else None)
    print(m, "none", pm("none"), "outside", pm("outside"))
