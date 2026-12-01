"""TP1 → retest of the entry → continuation: is the "retest held" re-entry worth taking?  Pre-registered 2 Dec 2026.

usage: python -I scripts/tp1_retest_check.py DIR_WITH_YAHOO_1H_JSON

Replica of the sniper geometry (the live history lives in production): every trading day 08:00 UTC, a LONG and a
SHORT per market · R = 2.5 × 24-bar hourly ATR · TP1 = +1R → stop to breakeven · TP2 = +2R · max HOLD hours.
Setup (owner's EUR/NZD, 1 Dec): after TP1, price pulls back to within 0.25R of the entry WITHOUT touching it (the
breakeven stop holds). Confirmation: the first hourly close back beyond the high (long) / low (short) of the bar
that made the retest extreme. Re-entry at that close · stop 0.1R beyond the retest extreme · target the original TP2.
A day / bar touching both stop and target = loss. Compared with: P(TP2) for ALL trades that hit TP1, and the
same re-entry taken at a RANDOM later bar inside the same pullback zone (control).
"""
import datetime as dt
import json
import math
import os
import random
import statistics as st
import sys

DIR = sys.argv[1]
HOLD = int(sys.argv[2]) if len(sys.argv) > 2 else 120
FLOOR = float(sys.argv[3]) if len(sys.argv) > 3 else 0.0     # minimum stop distance in R (spread / slippage realism)


def load(p):
    d = json.load(open(p))["chart"]["result"][0]
    q = d["indicators"]["quote"][0]
    return [(dt.datetime.fromtimestamp(t, dt.timezone.utc), o, h, l, c)
            for t, o, h, l, c in zip(d["timestamp"], q["open"], q["high"], q["low"], q["close"]) if None not in (o, h, l, c)]


def walk(b, k0, s, entry, stop, tgt, end):
    """R of a trade from bar k0+1: stop first on a bar touching both."""
    risk = abs(entry - stop)
    for k in range(k0 + 1, len(b)):
        t, o, h, lo, c = b[k]
        if t > end:
            return s * (b[k - 1][4] - entry) / risk
        if (lo <= stop) if s > 0 else (h >= stop):
            return -1.0
        if (h >= tgt) if s > 0 else (lo <= tgt):
            return abs(tgt - entry) / risk
    return None


rnd = random.Random(11)
setups, control, tp1_all, limit = [], [], [], []
for fn in sorted(os.listdir(DIR)):
    if not fn.endswith(".json"):
        continue
    b = load(os.path.join(DIR, fn))
    for i in range(30, len(b) - HOLD - 1):
        if b[i][0].hour != 8 or b[i][0].weekday() > 4:
            continue
        R = 2.5 * st.mean(max(b[k][2], b[k - 1][4]) - min(b[k][3], b[k - 1][4]) for k in range(i - 23, i + 1))
        e = b[i][4]
        end = b[i][0] + dt.timedelta(hours=HOLD)
        for s in (1, -1):
            stop, tp1, tp2 = e - s * R, e + s * R, e + s * 2 * R
            k1 = None
            for k in range(i + 1, len(b)):
                t, o, h, lo, c = b[k]
                if t > end or ((lo <= stop) if s > 0 else (h >= stop)):
                    break
                if (h >= tp1) if s > 0 else (lo <= tp1):
                    k1 = k
                    break
            if k1 is None:
                continue
            # LIMIT (honest control): after TP1 a resting buy limit at entry + 0.25R, filled on the first touch,
            # stop 0.5R beyond the ORIGINAL entry, target TP2 — taken whether or not a bounce follows
            lim, lstop = e + s * 0.25 * R, e - s * 0.5 * R
            for k in range(k1 + 1, len(b)):
                t, o, h, lo, c = b[k]
                if t > end or ((h >= tp2) if s > 0 else (lo <= tp2)):
                    break
                if (lo <= lim) if s > 0 else (h >= lim):
                    if (lo <= lstop) if s > 0 else (h >= lstop):          # same bar through the stop: loss
                        limit.append({"r": -1.0, "year": t.year})
                    else:
                        rl = walk(b, k, s, lim, lstop, tp2, end)
                        if rl is not None:
                            limit.append({"r": rl, "year": t.year})
                    break
            # after TP1 (stop at breakeven): ONE forward pass — the retest extreme, the zone bars and the
            # confirmation only use bars up to that moment (no lookahead into the rest of the pullback)
            reached_tp2, ext, zone, conf = False, None, [], None
            for k in range(k1 + 1, len(b)):
                t, o, h, lo, c = b[k]
                if t > end:
                    break
                adverse = lo if s > 0 else h
                if s * (adverse - e) <= 0:                       # breakeven touched → runner out
                    break
                if (h >= tp2) if s > 0 else (lo <= tp2):
                    reached_tp2 = True
                    break
                if s * (adverse - e) <= 0.25 * R:                # inside the retest zone, entry held
                    if ext is None or s * (adverse - ext[1]) < 0:
                        ext = (k, adverse)
                    zone.append((k, ext[1]))                     # the extreme AS KNOWN at bar k
                    continue
                if ext is not None:
                    trig = b[ext[0]][2] if s > 0 else b[ext[0]][3]
                    if s * (c - trig) > 0:
                        conf = (k, ext[1])
                        break
            tp1_all.append(reached_tp2)
            if conf is None:
                continue
            k_c, xv = conf
            re_stop = xv - s * 0.1 * R
            if FLOOR and abs(b[k_c][4] - re_stop) < FLOOR * R:
                re_stop = b[k_c][4] - s * FLOOR * R
            if s * (b[k_c][4] - re_stop) <= 0 or s * (tp2 - b[k_c][4]) <= 0:
                continue
            r = walk(b, k_c, s, b[k_c][4], re_stop, tp2, end)
            if r is None:
                continue
            kz, xz = rnd.choice(zone)                          # control: random zone bar, its known extreme
            rs_ = xz - s * 0.1 * R
            if FLOOR and abs(b[kz][4] - rs_) < FLOOR * R:
                rs_ = b[kz][4] - s * FLOOR * R
            if s * (b[kz][4] - rs_) > 0 and s * (tp2 - b[kz][4]) > 0:
                rc = walk(b, kz, s, b[kz][4], rs_, tp2, end)
                if rc is not None:
                    control.append(rc)
            setups.append({"r": r, "year": b[k_c][0].year, "mkt": fn[:-5],
                           "rr": abs(tp2 - b[k_c][4]) / abs(b[k_c][4] - re_stop)})


def show(name, rs):
    m = st.mean(rs)
    t = m / (st.stdev(rs) / math.sqrt(len(rs)))
    print(f"{name}: n {len(rs)} · avg {m:+.3f}R · win {100 * sum(x > 0 for x in rs) / len(rs):.0f}% · t {t:+.2f}")


print(f"hold {HOLD} h · trades that hit TP1: {len(tp1_all)} · of those reached TP2: {100 * sum(tp1_all) / len(tp1_all):.0f}%")
show("RETEST-HELD re-entry (confirmed)", [x["r"] for x in setups])
show("control: random bar in the zone (BIASED: sampled only where a bounce followed)", control)
show("LIMIT in the retest zone (entry+0.25R, stop entry−0.5R, target TP2) — honest", [x["r"] for x in limit])
for yrs in ((2024, 2025), (2026, 2026)):
    sub = [x["r"] for x in limit if yrs[0] <= x["year"] <= yrs[1]]
    if len(sub) > 10:
        show(f"   limit {yrs[0]}-{yrs[1]}", sub)
for yrs in ((2024, 2025), (2026, 2026)):
    sub = [x["r"] for x in setups if yrs[0] <= x["year"] <= yrs[1]]
    if len(sub) > 10:
        show(f"   {yrs[0]}-{yrs[1]}", sub)
print(f"median planned reward:risk of the re-entry: {st.median(x['rr'] for x in setups):.2f}")
by = {}
for x in setups:
    by.setdefault(x["mkt"], []).append(x["r"])
print("per market avg R:", {k: (len(v), round(st.mean(v), 2)) for k, v in sorted(by.items())})
