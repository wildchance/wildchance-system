"""Re-test the paper strategies with the LIVE code on all history (Binance 30m: PAXG for gold, BTCUSDT).

usage: python -I scripts/paper_retest.py REPO_ROOT DIR_WITH_PAXG_AND_BTC_JSON   (rows [ms, o, h, l, c])

Runs services/paper_strats.py's own functions (gold_london_bo, gold_turtle, btc_monday_bo) over Aug 2020 → today,
tags each trade with the live regime filters (vol cone for London, daily trend for the turtle), and reports by
year and by the original research windows (out-of-sample Aug 2020 – Apr 2025, the research year after).
"""
import datetime as dt
import json
import math
import os
import statistics as st
import sys

ROOT, DIR = sys.argv[1], sys.argv[2]
sys.path.insert(0, ROOT)
from services import paper_strats as ps  # noqa: E402


def bars(name):
    rows = json.load(open(os.path.join(DIR, name)))
    return ps._ny([{"t": dt.datetime.fromtimestamp(r[0] / 1000, dt.timezone.utc), "open": r[1], "high": r[2],
                    "low": r[3], "close": r[4]} for r in rows])


def daily_hist(b):
    keys, d = ps._days(b)
    return [{"d": k, "c": d[k][-1]["c"]} for k in keys]


def rec(trades):
    pn = [t["pnl_pct"] for t in trades if t.get("pnl_pct") is not None]
    if not pn:
        return "n 0"
    w = [x for x in pn if x > 0]
    loss = -sum(x for x in pn if x < 0)
    m = st.mean(pn)
    t = m / (st.stdev(pn) / math.sqrt(len(pn))) if len(pn) > 2 and st.stdev(pn) else 0
    return (f"n {len(pn):4d} · win {100 * len(w) / len(pn):3.0f}% · avg {m:+.3f}% · total {sum(pn):+.1f}% · "
            f"PF {sum(w) / loss if loss else float('inf'):.2f} · t {t:+.2f}")


def show(name, trades, key=None, val=None):
    sel = [t for t in trades if key is None or t.get(key) == val]
    print(f"\n== {name}" + (f" — {key} {val} only" if key else ""))
    print(f"   all          {rec(sel)}")
    for lab, a, b in (("OOS 2020-08..2025-04", "2020-08", "2025-04-30"), ("2025-05..2026-11-28", "2025-05", "2026-11-28"),
                      ("since 2026-11-29 (forward)", "2026-11-29", "2099")):
        print(f"   {lab:27s}{rec([t for t in sel if a <= t['opened'][:10] <= b])}")
    for y in range(2020, 2027):
        sub = [t for t in sel if t["opened"][:4] == str(y)]
        if sub:
            print(f"   {y}         {rec(sub)}")


gold = bars("PAXG.json")
gd = daily_hist(gold)
lon = [t for t in ps.gold_london_bo(gold, gd) if t["exit"] is not None]
ps.tag_vol(lon, gd)
show("Gold London breakout of the Asian box", lon)
show("Gold London breakout of the Asian box", lon, "vol", "HIGH")
tur = [t for t in ps.gold_turtle(gold, gd) if t["exit"] is not None]
ps.tag_trend(tur, gd)
show("Gold weekly turtle soup", tur)
show("Gold weekly turtle soup", tur, "trend", "DOWN")
btc = bars("BTC.json")
bd = daily_hist(btc)
bt = [t for t in ps.btc_monday_bo(btc, bd) if t["exit"] is not None]
show("BTC Monday range breakout (trend)", bt)
print("\nlast 5 BTC trades:", [(t["opened"][:10], "L" if t["side"] > 0 else "S", t["pnl_pct"]) for t in bt[-5:]])
