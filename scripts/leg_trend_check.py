"""Owner's rule: don't trade AGAINST the trend of the currency you are betting on (judged vs USD).
Pre-registered 2 Dec 2026 — after EUR/CHF + CAD/CHF sells (= long CHF while USD/CHF trended up, CHF weak) lost,
and NZD/USD sell + EUR/NZD buy (= short NZD while NZD/USD trended down) won.

usage: python -I scripts/leg_trend_check.py DIR_WITH_YAHOO_DAILY_JSON

Currency trend vs USD (point-in-time, from closes BEFORE the entry day): EUR from EURUSD, GBP GBPUSD, AUD AUDUSD,
NZD NZDUSD, JPY from USDJPY (inverted), CHF USDCHF (inv.), CAD USDCAD (inv.), USD from DXY.
  D  daily: +1 if close > SMA20 > SMA60, −1 if close < SMA20 < SMA60, else 0
  W  weekly: the same on Friday closes with SMA10 / SMA30 weeks
A trade long A / short B on a cross is
  QUOTE-against: it is long the quote currency while the quote trends weak, or short it while it trends strong
  ANY-against:   long a currency trending weak OR short a currency trending strong (either leg)
Trades: crosses only (the USD pairs have one non-USD leg), every day a LONG and a SHORT at the close · stop 1 × ATR14 ·
two plans: (1) target 2R, 10 days; (2) sniper plan TP1 1R → stop to breakeven → TP2 2R, 10 days. ~0.05R costs.
4 variants (2 rules × 2 trend frames) → judged on both plans and both halves (2006–17 / 2018–26).
"""
import datetime as dt
import json
import math
import os
import statistics as st
import sys

DIR = sys.argv[1]
USDLEG = {"EUR": ("EURUSD=X.json", 1), "GBP": ("GBPUSD=X.json", 1), "AUD": ("AUDUSD=X.json", 1),
          "NZD": ("NZDUSD=X.json", 1), "JPY": ("USDJPY=X.json", -1), "CHF": ("USDCHF=X.json", -1),
          "CAD": ("USDCAD=X.json", -1), "USD": ("DX-Y.NYB.json", 1)}
CROSSES = ["EURCHF", "CADCHF", "GBPCHF", "AUDCHF", "CHFJPY", "EURJPY", "GBPJPY", "AUDJPY", "NZDJPY", "EURGBP",
           "EURAUD", "EURNZD", "EURCAD", "GBPAUD", "AUDCAD"]


def load(name):
    d = json.load(open(os.path.join(DIR, name)))["chart"]["result"][0]
    q = d["indicators"]["quote"][0]
    return {dt.datetime.fromtimestamp(t, dt.timezone.utc).date(): (o, h, l, c)
            for t, o, h, l, c in zip(d["timestamp"], q["open"], q["high"], q["low"], q["close"]) if None not in (o, h, l, c)}


def tr(closes, a, b):
    if len(closes) < b:
        return 0
    ma, mb, c = sum(closes[-a:]) / a, sum(closes[-b:]) / b, closes[-1]
    return 1 if c > ma > mb else -1 if c < ma < mb else 0


# currency strength series: closes in "currency vs USD" terms (inverted where USD is the base)
strength = {}
for ccy, (fn, k) in USDLEG.items():
    s = load(fn)
    strength[ccy] = {d: (v[3] if k > 0 else 1 / v[3]) for d, v in s.items()}


def ccy_trend(ccy, day, frame):
    ser = strength[ccy]
    days = [d for d in ser if d < day]
    days.sort()
    if frame == "D":
        return tr([ser[d] for d in days[-60:]], 20, 60)
    fr = [ser[d] for d in days if d.weekday() == 4][-30:]
    return tr(fr, 10, 30)


def plan_r(p, days, i, s, R, sniper):
    e = p[days[i]][3]
    stop, tp1, tp2 = e - s * R, e + s * R, e + s * 2 * R
    hit1 = False
    for k in range(i + 1, i + 11):
        o, h, l, c = p[days[k]]
        if (l <= stop) if s > 0 else (h >= stop):
            return 0.5 if (sniper and hit1) else -1.0
        if sniper and not hit1 and ((h >= tp1) if s > 0 else (l <= tp1)):
            hit1, stop = True, e
        if (h >= tp2) if s > 0 else (l <= tp2):
            return 1.5 if sniper else 2.0
    move = s * (p[days[i + 10]][3] - e) / R
    return (0.5 + 0.5 * move) if (sniper and hit1) else move


rows = []
memo = {}
for pair in CROSSES:
    fn = f"{pair}=X.json"
    if not os.path.exists(os.path.join(DIR, fn)):
        continue
    base, quote = pair[:3], pair[3:]
    p = load(fn)
    days = sorted(p)
    for i in range(300, len(days) - 11, 2):                  # every other day keeps runtime sane
        d = days[i]
        trs = [max(p[days[k]][1], p[days[k - 1]][3]) - min(p[days[k]][2], p[days[k - 1]][3]) for k in range(i - 13, i + 1)]
        R = st.mean(trs)
        tt = {}
        for frame in ("D", "W"):
            for c in (base, quote):
                key = (c, d, frame)
                if key not in memo:
                    memo[key] = ccy_trend(c, d, frame)
                tt[(c, frame)] = memo[key]
        for s in (1, -1):                                    # s=+1: long base / short quote
            long_c, short_c = (base, quote) if s > 0 else (quote, base)
            rec = {"pair": pair, "year": d.year,
                   "r2": plan_r(p, days, i, s, R, False) - 0.05, "rs": plan_r(p, days, i, s, R, True) - 0.05}
            for frame in ("D", "W"):
                tl, ts = tt[(long_c, frame)], tt[(short_c, frame)]
                # QUOTE-against: the trade's stance on the QUOTE currency fights the quote's trend
                q_stance = -s                                # long base = short quote
                rec[f"quote_{frame}"] = (q_stance * tt[(quote, frame)] < 0)
                rec[f"any_{frame}"] = (tl < 0) or (ts > 0)
                rec[f"with_{frame}"] = (tl >= 0 and ts <= 0 and (tl > 0 or ts < 0))
            rows.append(rec)


def show(name, sel, key):
    rs = [r[key] for r in sel]
    if len(rs) < 50:
        print(f"{name}: n {len(rs)}")
        return
    m = st.mean(rs)
    t = m / (st.stdev(rs) / math.sqrt(len(rs)))
    h = [st.mean([r[key] for r in sel if a <= r["year"] <= b] or [0]) for a, b in ((2006, 2017), (2018, 2026))]
    print(f"  {name:44s} n {len(rs):6d} · avg {m:+.3f}R · win {100 * sum(x > 0 for x in rs) / len(rs):.0f}% · t {t:+.2f} · "
          f"06-17 {h[0]:+.3f} / 18-26 {h[1]:+.3f}")


for key, lab in (("r2", "plan 1: stop 1 ATR, target 2R, 10 days"), ("rs", "plan 2: sniper TP1 → BE → TP2")):
    print(f"\n== {lab}")
    show("all cross trades", rows, key)
    for frame in ("D", "W"):
        show(f"[{frame}] AGAINST the quote currency's trend", [r for r in rows if r[f"quote_{frame}"]], key)
        show(f"[{frame}] not against the quote's trend", [r for r in rows if not r[f"quote_{frame}"]], key)
        show(f"[{frame}] AGAINST either leg's trend", [r for r in rows if r[f"any_{frame}"]], key)
        show(f"[{frame}] WITH both legs (long strong / short weak)", [r for r in rows if r[f"with_{frame}"]], key)
print("\nCHF crosses, sniper plan, [W] against the CHF (quote) trend vs not:")
chf = [r for r in rows if r["pair"].endswith("CHF")]
show("against CHF trend", [r for r in chf if r["quote_W"]], "rs")
show("not against", [r for r in chf if not r["quote_W"]], "rs")
