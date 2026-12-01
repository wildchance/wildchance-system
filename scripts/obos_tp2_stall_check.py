"""Does an overbought / oversold reading near TP2 (after TP1) predict a stall?  Pre-registered 2 Dec 2026.

usage: python -I scripts/obos_tp2_stall_check.py DIR_WITH_YAHOO_1H_JSON   (Yahoo chart JSON, range=730d, interval=1h)

Trades (a replica of the sniper geometry — the live signal history lives in production): every trading
day at 08:00 UTC, one LONG and one SHORT per market. R = 2.5 × the 24-bar hourly ATR. TP1 = +1R → stop to
breakeven (the sniper plan) · TP2 = +2R · max 72 h. Among trades past TP1, at the FIRST hourly close within
0.5R of TP2 (≥ +1.5R) we read the stretch in the trade's favour:
  A  z-score of the last 20 hourly closes ≥ 2 (the live "close partials" alert)
  B  RSI-14 ≥ 70 for longs / ≤ 30 for shorts
Outcome: STALL = TP2 not reached (back to breakeven or out of time). Payoff: bank at that close (+x R)
vs keep holding to TP2 / breakeven / 72 h. 2 variants × 1 question.
C (the live "close partials" rule): at the FIRST hourly close in profit with z ≥ 2 in favour (before or after
TP1), bank ½ there and move the stop to breakeven — vs the plain plan. Same trades, paired difference.
"""
import datetime as dt
import json
import math
import os
import statistics as st
import sys

DIR = sys.argv[1]


def load(path):
    d = json.load(open(path))["chart"]["result"][0]
    q = d["indicators"]["quote"][0]
    return [(dt.datetime.fromtimestamp(t, dt.timezone.utc), o, h, l, c)
            for t, o, h, l, c in zip(d["timestamp"], q["open"], q["high"], q["low"], q["close"]) if None not in (o, h, l, c)]


def z20(cl, i):
    w = cl[i - 19:i + 1]
    sd = st.stdev(w)
    return (cl[i] - st.mean(w)) / sd if sd else 0.0


def rsi14(cl, i):
    g = sum(max(0, cl[k] - cl[k - 1]) for k in range(i - 13, i + 1))
    l_ = sum(max(0, cl[k - 1] - cl[k]) for k in range(i - 13, i + 1))
    return 100.0 if l_ == 0 else 100 - 100 / (1 + g / l_)


rows, paired = [], []


def plan(b, i, s, e, R, k0=None, bank=None):
    """Run the sniper plan from bar i; optionally bank ½ at bar k0's close (bank price) and stop → BE."""
    stop, tp1, tp2 = e - s * R, e + s * R, e + s * 2 * R
    banked, half_open, past_tp1 = 0.0, 1.0, False
    end = b[i][0] + dt.timedelta(hours=72)
    for k in range(i + 1, len(b)):
        t, o, h, lo, c = b[k]
        if t > end:
            return banked + half_open * s * (b[k - 1][4] - e) / R if not past_tp1 else banked + 0.5 * s * (b[k - 1][4] - e) / R
        if (lo <= stop) if s > 0 else (h >= stop):
            return banked + (0.0 if stop == e else -half_open) if not past_tp1 else banked
        if not past_tp1 and ((h >= tp1) if s > 0 else (lo <= tp1)):
            past_tp1 = True
            if bank is None or k <= (k0 or -1):
                banked += 0.5 * 1.0
            stop = e
        if past_tp1 and ((h >= tp2) if s > 0 else (lo <= tp2)):
            return banked + 0.5 * 2.0
        if k == k0 and bank is not None:
            banked += 0.5 * s * (bank - e) / R
            half_open, stop = 0.5, e
            if past_tp1:                                     # TP1 half already banked: this banks the runner
                return banked
    return banked


for fn in sorted(os.listdir(DIR)):
    if not fn.endswith(".json"):
        continue
    b = load(os.path.join(DIR, fn))
    cl = [x[4] for x in b]
    for i in range(30, len(b) - 73):
        if b[i][0].hour != 8 or b[i][0].weekday() > 4:
            continue
        atr = st.mean(max(b[k][2], b[k - 1][4]) - min(b[k][3], b[k - 1][4]) for k in range(i - 23, i + 1))
        R = 2.5 * atr
        if R <= 0:
            continue
        e = b[i][4]
        for s in (1, -1):
            stop, tp1, tp2 = e - s * R, e + s * R, e + s * 2 * R
            past_tp1, near, out = False, None, None
            end = b[i][0] + dt.timedelta(hours=72)
            for k in range(i + 1, len(b)):
                t, o, h, lo, c = b[k]
                if t > end:
                    out = ("time", s * (b[k - 1][4] - e) / R)
                    break
                if (lo <= stop) if s > 0 else (h >= stop):
                    out = ("stop", -1.0 if not past_tp1 else 0.5)   # after TP1: half banked at 1R, rest at BE
                    break
                if not past_tp1 and ((h >= tp1) if s > 0 else (lo <= tp1)):
                    past_tp1, stop = True, e                    # sniper: stop to breakeven after TP1
                if past_tp1 and ((h >= tp2) if s > 0 else (lo <= tp2)):
                    out = ("tp2", 1.5)                          # ½ at 1R + ½ at 2R
                    break
                if past_tp1 and near is None and s * (c - e) >= 1.5 * R:
                    near = {"z": s * z20(cl, k), "rsi": rsi14(cl, k) if s > 0 else 100 - rsi14(cl, k),
                            "bank_r": 0.5 + 0.5 * s * (c - e) / R, "year": t.year, "mkt": fn[:-5]}
            flag = None
            for k in range(i + 1, min(len(b), i + 73)):
                if s * (b[k][4] - e) > 0 and s * z20(cl, k) >= 2 and s * (b[k][4] - e) < 2 * R:
                    flag = k
                    break
            if flag:
                hold = plan(b, i, s, e, R)
                bank = plan(b, i, s, e, R, flag, b[flag][4])
                paired.append(bank - hold)
            if near and out:
                near["stall"] = out[0] != "tp2"
                near["hold_r"] = out[1] if out[0] != "time" else 0.5 + 0.5 * max(0.0, out[1])
                rows.append(near)


def report(name, stretched):
    a = [r for r in rows if stretched(r)]
    b2 = [r for r in rows if not stretched(r)]
    pa, pb = sum(r["stall"] for r in a) / len(a), sum(r["stall"] for r in b2) / len(b2)
    p = (sum(r["stall"] for r in rows)) / len(rows)
    z = (pa - pb) / math.sqrt(p * (1 - p) * (1 / len(a) + 1 / len(b2)))
    gain = [r["bank_r"] - r["hold_r"] for r in a]
    gm, gt = st.mean(gain), st.mean(gain) / (st.stdev(gain) / math.sqrt(len(gain)))
    halves = []
    for yrs in ((2024, 2025), (2026, 2026)):
        aa = [r for r in a if yrs[0] <= r["year"] <= yrs[1]]
        bb = [r for r in b2 if yrs[0] <= r["year"] <= yrs[1]]
        if aa and bb:
            halves.append(f"{yrs[0]}-{yrs[1]}: {100 * sum(r['stall'] for r in aa) / len(aa):.0f}% vs "
                          f"{100 * sum(r['stall'] for r in bb) / len(bb):.0f}% (n {len(aa)}/{len(bb)})")
    print(f"{name}: stretched n {len(a)} stall {100 * pa:.0f}% | not stretched n {len(b2)} stall {100 * pb:.0f}% | "
          f"z {z:+.2f} | bank-at-flag minus hold: {gm:+.3f}R (t {gt:+.2f}) | " + " · ".join(halves))


print(f"trades that reached within 0.5R of TP2 after TP1: {len(rows)} · overall stall {100 * sum(r['stall'] for r in rows) / len(rows):.0f}%")
report("A z-score ≥ 2", lambda r: r["z"] >= 2)
report("B RSI ≥ 70 / ≤ 30", lambda r: r["rsi"] >= 70)
pm = st.mean(paired)
print(f"C live 'close partials' rule (bank ½ at the first z≥2 in profit): n {len(paired)} · "
      f"bank minus plain plan {pm:+.3f}R per trade (t {pm / (st.stdev(paired) / math.sqrt(len(paired))):+.2f}) · "
      f"better {100 * sum(x > 0 for x in paired) / len(paired):.0f}% / worse {100 * sum(x < 0 for x in paired) / len(paired):.0f}%")
