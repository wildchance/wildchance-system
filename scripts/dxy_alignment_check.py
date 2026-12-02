"""Do FX trades AGAINST the "DXY-implied direction" lose?  Pre-registered 2 Dec 2026 (owner: EUR/CHF and CAD/CHF
sells lost — counter-trend, and the pairs move WITH the dollar index, which was trending up).

usage: python -I scripts/dxy_alignment_check.py DIR_WITH_YAHOO_DAILY_JSON   (DX-Y.NYB + the pairs, 2006 →)

Point-in-time, daily closes:
  corr      60-day correlation of the pair's daily returns with DXY's, using days BEFORE the entry day
  DXY trend +1 if close > SMA20 > SMA60, −1 if close < SMA20 < SMA60, else 0 (same rule for the pair's own trend)
  implied   sign(corr) × DXY trend when |corr| ≥ 0.4, else 0  → the side the dollar is pulling this pair
Trades: every day, a LONG and a SHORT at the close · stop 1 × ATR14 · target 2R · max 10 days · stop first when a
day touches both. Groups: WITH implied / AGAINST implied / neutral, the pair's own trend with / against, and both.
"""
import datetime as dt
import json
import math
import os
import statistics as st
import sys

DIR = sys.argv[1]


def load(name):
    d = json.load(open(os.path.join(DIR, name)))["chart"]["result"][0]
    q = d["indicators"]["quote"][0]
    return {dt.datetime.fromtimestamp(t, dt.timezone.utc).date(): (o, h, l, c)
            for t, o, h, l, c in zip(d["timestamp"], q["open"], q["high"], q["low"], q["close"]) if None not in (o, h, l, c)}


def trend(closes):
    if len(closes) < 60:
        return 0
    m20, m60, c = sum(closes[-20:]) / 20, sum(closes[-60:]) / 60, closes[-1]
    return 1 if c > m20 > m60 else -1 if c < m20 < m60 else 0


def corr(a, b):
    ma, mb = st.mean(a), st.mean(b)
    va, vb = sum((x - ma) ** 2 for x in a), sum((y - mb) ** 2 for y in b)
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb) if va and vb else 0.0


dxy = load("DX-Y.NYB.json")
rows = []
now_state = {}
for fn in sorted(os.listdir(DIR)):
    if not fn.endswith("=X.json"):
        continue
    pair = fn.replace("=X.json", "")
    p = load(fn)
    days = sorted(d for d in p if d in dxy)
    pc = [p[d][3] for d in days]
    dc = [dxy[d][3] for d in days]
    for i in range(80, len(days) - 11):
        rp = [pc[k] / pc[k - 1] - 1 for k in range(i - 59, i)]       # returns up to the day BEFORE entry
        rd = [dc[k] / dc[k - 1] - 1 for k in range(i - 59, i)]
        c = corr(rp, rd)
        dt_ = trend(dc[:i])
        own = trend(pc[:i])
        implied = (1 if c > 0 else -1) * dt_ if abs(c) >= 0.4 else 0
        trs = [max(p[days[k]][1], pc[k - 1]) - min(p[days[k]][2], pc[k - 1]) for k in range(i - 13, i + 1)]
        R = st.mean(trs)
        e = pc[i]
        for s in (1, -1):
            stop, tgt = e - s * R, e + s * 2 * R
            res = None
            for k in range(i + 1, i + 11):
                o, h, l, cl = p[days[k]]
                if (l <= stop) if s > 0 else (h >= stop):
                    res = -1.0
                    break
                if (h >= tgt) if s > 0 else (l <= tgt):
                    res = 2.0
                    break
            if res is None:
                res = s * (pc[i + 10] - e) / R
            rows.append({"pair": pair, "year": days[i].year, "r": res - 0.05,         # ~0.05R costs
                         "imp": s * implied, "own": s * own, "corr": c})
    rp = [pc[k] / pc[k - 1] - 1 for k in range(len(pc) - 60, len(pc))]
    rd = [dc[k] / dc[k - 1] - 1 for k in range(len(dc) - 60, len(dc))]
    now_state[pair] = (round(corr(rp, rd), 2), trend(pc))
now_state["DXY trend now"] = trend([dxy[d][3] for d in sorted(dxy)])


def show(name, sel):
    rs = [r["r"] for r in sel]
    if len(rs) < 30:
        print(f"{name}: n {len(rs)}")
        return
    m = st.mean(rs)
    t = m / (st.stdev(rs) / math.sqrt(len(rs)))
    split = []
    for y0, y1 in ((2006, 2017), (2018, 2026)):
        sub = [r["r"] for r in sel if y0 <= r["year"] <= y1]
        split.append(f"{st.mean(sub):+.3f}" if sub else "—")
    print(f"{name:58s} n {len(rs):6d} · avg {m:+.3f}R · win {100 * sum(x > 0 for x in rs) / len(rs):.0f}% · t {t:+.2f} · "
          f"2006-17 {split[0]} / 2018-26 {split[1]}")


show("ALL trades (baseline)", rows)
show("WITH the DXY-implied direction", [r for r in rows if r["imp"] > 0])
show("AGAINST the DXY-implied direction", [r for r in rows if r["imp"] < 0])
show("no DXY pull (|corr| < 0.4 or DXY flat)", [r for r in rows if r["imp"] == 0])
show("WITH the pair's own trend", [r for r in rows if r["own"] > 0])
show("AGAINST the pair's own trend", [r for r in rows if r["own"] < 0])
show("AGAINST both (DXY-implied AND own trend)", [r for r in rows if r["imp"] < 0 and r["own"] < 0])
show("WITH both", [r for r in rows if r["imp"] > 0 and r["own"] > 0])
print("\nCHF crosses only:")
chf = [r for r in rows if r["pair"].endswith("CHF")]
show("   CHF crosses AGAINST DXY-implied", [r for r in chf if r["imp"] < 0])
show("   CHF crosses WITH DXY-implied", [r for r in chf if r["imp"] > 0])
print("\nnow (60-day corr with DXY, own trend):", now_state)
