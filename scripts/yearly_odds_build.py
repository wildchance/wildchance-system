"""Build data/yearly_odds.json — "runner odds" for the yearly CBDR ladder.

For every completed anchor year (Q1 body box, levels in box units, alive Apr Y → Dec Y+1)
on 16 markets, 2000 → today: once the projection has reached level k, how often did it go
on to reach k + 0.5, k + 1, … before the anchor expired? Grouped by asset class because
single markets have too few years. Point-in-time: a level only counts as "reached" by the
bars after the box closed; the conditional odds use the whole remaining window.

Usage: python scripts/yearly_odds_build.py <dir of {SYMBOL}.json daily bars [[ts,o,h,l,c],…]>
"""

from __future__ import annotations

import datetime as dt
import glob
import json
import os
import sys
from collections import defaultdict

GROUPS = {"metals": {"XAUUSD", "XAGUSD"},
          "fx": {"EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "NZDUSD", "USDCAD", "USDCHF", "EURJPY", "GBPJPY", "DXY"},
          "risk": {"SPX500", "NAS100", "US30", "BTCUSD"}}
UP = [x / 2 for x in range(3, 13)]           # 1.5 … 6
DOWN = [-x / 2 for x in range(1, 11)]        # −0.5 … −5


def boxes(bars):
    q = defaultdict(list)
    for b in bars:
        if b[0].month <= 3:
            q[b[0].year].append(b)
    out = {}
    for y, bs in q.items():
        if len(bs) >= 50 and bs[0][0].month == 1 and bs[0][0].day <= 7:
            lo, hi = min(min(b[1], b[4]) for b in bs), max(max(b[1], b[4]) for b in bs)
            if hi > lo:
                out[y] = (lo, hi)
    return out


CHECKPOINTS = ((1, 31), (2, 15), (2, 28), (3, 15))


def q1_progress(bars, y):
    """How much of year y's final Q1 body range was already set at each checkpoint."""
    bs = [b for b in bars if b[0].year == y and b[0].month <= 3]
    if len(bs) < 50 or bs[0][0].day > 7 or bs[-1][0] < dt.date(y, 3, 25):
        return None
    lo, hi = min(min(b[1], b[4]) for b in bs), max(max(b[1], b[4]) for b in bs)
    out = {}
    for mo, da in CHECKPOINTS:
        part = [b for b in bs if b[0] <= dt.date(y, mo, da)]
        plo, phi = min(min(b[1], b[4]) for b in part), max(max(b[1], b[4]) for b in part)
        out[f"{mo:02d}-{da:02d}"] = ((phi - plo) / (hi - lo), phi == hi, plo == lo)
    return out


def main(src: str, out: str = "data/yearly_odds.json") -> None:
    runs = defaultdict(list)                  # group → [(peak_up, peak_down)]
    prog = defaultdict(lambda: defaultdict(list))
    for p in sorted(glob.glob(os.path.join(src, "*.json"))):
        sym = os.path.basename(p)[:-5]
        g = next((k for k, v in GROUPS.items() if sym in v), None)
        if not g:
            continue
        bars = [(dt.datetime.fromtimestamp(t, dt.timezone.utc).date(), o, h, l, c)
                for t, o, h, l, c in json.load(open(p))]
        for y in boxes(bars):
            qp = q1_progress(bars, y)
            for k, v in (qp or {}).items():
                prog[g][k].append(v)
        for y, (lo, hi) in boxes(bars).items():
            w = [b for b in bars if (b[0].year == y and b[0].month >= 4) or b[0].year == y + 1]
            if not w or w[-1][0] < dt.date(y + 1, 12, 15):
                continue                      # anchor not finished yet
            u = hi - lo
            runs[g].append(((max(b[2] for b in w) - lo) / u, (min(b[3] for b in w) - lo) / u))
    res = {"built": dt.date.today().isoformat(), "horizon": "box close (Mar Y) → Dec Y+1", "groups": {}}
    for g, rs in runs.items():
        cell = {"anchors": len(rs), "up": {}, "down": {}}
        for side, steps, idx, cmp in (("up", UP, 0, lambda a, b: a >= b), ("down", DOWN, 1, lambda a, b: a <= b)):
            for i, k in enumerate(steps):
                hit = [r for r in rs if cmp(r[idx], k)]
                cell[side][f"{k:g}"] = {"n": len(hit), "pct_any": round(100 * len(hit) / len(rs)),
                                        "next": {f"{k2:g}": round(100 * sum(cmp(r[idx], k2) for r in hit) / len(hit))
                                                 for k2 in steps[i + 1:i + 3]} if hit else {}}
        qp = {}
        for k, v in sorted(prog[g].items()):
            r = sorted(x[0] for x in v)
            qp[k] = {"n": len(v), "share_med": round(r[len(r) // 2], 3), "share_p25": round(r[len(r) // 4], 3),
                     "high_set": round(100 * sum(x[1] for x in v) / len(v)), "low_set": round(100 * sum(x[2] for x in v) / len(v))}
        cell["q1_progress"] = qp
        res["groups"][g] = cell
    json.dump(res, open(out, "w"), indent=1)
    print(f"{out}: " + ", ".join(f"{g} {c['anchors']} anchors" for g, c in res["groups"].items()))


if __name__ == "__main__":
    main(sys.argv[1], *(sys.argv[2:3]))
