"""Gold forward desk — the two gold leads, forward-tested the same way as the COT focus 5.

1. London breakout, HIGH-vol days only (services/paper_strats.py `gold_london_bo`, docs/research/REGIME_FILTER.md)
   Asian box 19:00–24:00 NY → first 30-min close outside it 02:00–05:00 NY · stop: the other side of the box ·
   target +2 box ranges · flat 16:00 NY. Only trades whose entry day is in the HIGH vol-cone state count.
   2020–26: 118 trades · 60 % win · PF 1.79 · positive every year · t 2.48 (luck bar 2.61) → lead, not proof.
   TP1 = +1R (1R = entry → stop) · TP2 = the +2-box target.

2. Gold yearly dev+3 / dev+4 break → retest → hold (docs/research/YEARLY_CBDR_RELAY.md)
   Yearly box = Q1 body (usable from April); levels in box units; an anchor lives Apr Y → Dec Y+1.
   First daily close above level k (3 or 4) → limit at the level on a retest within 40 days (gap → the open) →
   stop ½ box below the level (same-bar stop = loss) → hold to the end of the anchor's life. Longs only
   (shorts lost everywhere). Gold: +1.8 to +2.3 R vs +1.15 R for random entries, n 16–21 → lead.
   TP1 = the next level (k+1), TP2 = k+2 — report marks, the trade holds.

Forward record = trades opened from FORWARD_START. Council review needs ≥ 60 graded, mean R > 0, t ≥ 2 per
strategy (the yearly one trades a few times a year — it will take years; that is the honest bar).
Cards (TP hits) go to the owner's private chat only. Shadow: nothing reaches the council or the EA.
"""
import datetime as dt
import math
import time
from typing import Dict, List, Optional

KEY = "gold_forward"
FORWARD_START = "2026-12-02"
PROMOTE_N, PROMOTE_T = 60, 2.0
LEVELS = (3, 4)
RETEST_DAYS = 40


# ── 1. London breakout (HIGH vol) ────────────────────────────────────────────────────────────────
def london_r(t: Dict) -> Optional[float]:
    if t.get("exit") is None or t.get("stop") is None or t["entry"] == t["stop"]:
        return None
    return round(t["side"] * (t["exit"] - t["entry"]) / abs(t["entry"] - t["stop"]), 2)


def london_tps(t: Dict) -> List[Dict]:
    """TP1 = +1R, TP2 = the +2-box target — reached by the best price before the exit."""
    if t.get("stop") is None or t.get("mfe") is None:
        return []
    risk = abs(t["entry"] - t["stop"])
    s = t["side"]
    marks = [(1, t["entry"] + s * risk, "+1R"), (2, t["target"], "+2 box (target)")]
    return [{"tp": k, "price": round(p, 2), "label": lab} for k, p, lab in marks if s * (t["mfe"] - p) >= 0]


def london_forward(paper_state: Dict) -> Dict:
    st = paper_state.get("gold_london_bo") or {}
    fwd = lambda t: t.get("vol") == "HIGH" and t["opened"][:10] >= FORWARD_START and t.get("stop") is not None  # noqa: E731
    closed = [t for t in st.get("closed") or [] if fwd(t)]
    opens = [t for t in st.get("open_trades") or [] if fwd(t)]
    return {"closed": closed, "open": opens, "rs": [r for r in (london_r(t) for t in closed) if r is not None]}


# ── 3. Gold weekly turtle soup, trend DOWN only (paper `gold_turtle`, docs/research/REGIME_FILTER.md) ──
# Mon–Wed daily bar sweeps LAST week's low (high) and closes back inside → long (short) · stop: that bar's
# extreme · exit Friday close. Gold daily trend DOWN (close < SMA20 < SMA60) at entry: 40 · PF 2.10 (2020–26),
# t 1.76 → too thin; forward-tracked.
def turtle_forward(paper_state: Dict) -> Dict:
    st = paper_state.get("gold_turtle") or {}
    fwd = lambda t: t.get("trend") == "DOWN" and t["opened"][:10] >= FORWARD_START and t.get("stop") is not None  # noqa: E731
    closed = [t for t in st.get("closed") or [] if fwd(t)]
    opens = [t for t in st.get("open_trades") or [] if fwd(t)]
    return {"closed": closed, "open": opens, "rs": [r for r in (london_r(t) for t in closed) if r is not None]}


# ── 5. BTC Monday range breakout (paper `btc_monday_bo`) — forward-tracked, NOT promoted ─────────────
# Re-test 3 Dec 2026 (scripts/paper_retest.py, Binance 30m, live code): 128 trades · PF 0.83 overall;
# Aug 2020 – Apr 2025 PF 0.62 (−87 %); May 2025 → PF 2.46 (+39 %), 2026 PF 4.25 — a BTC down-trend year.
# Too regime-dependent for live money: same audit as the gold leads (60 graded, mean R > 0, t ≥ 2).
def btc_forward(paper_state: Dict) -> Dict:
    st = paper_state.get("btc_monday_bo") or {}
    fwd = lambda t: t["opened"][:10] >= FORWARD_START and t.get("stop") is not None  # noqa: E731
    closed = [t for t in st.get("closed") or [] if fwd(t)]
    opens = [t for t in st.get("open_trades") or [] if fwd(t)]
    return {"closed": closed, "open": opens, "rs": [r for r in (london_r(t) for t in closed) if r is not None]}


# ── 4. Gold / silver 20-day correlation breakdown (docs/research/GOLD_SILVER_DIVERGENCE.md) ────────
# 20-day daily-return correlation < 0.5 → gold's 20-day trend reversed over the next 20 days 74 % of the time
# in the research (23 OVERLAPPING samples, base 48 %). Counted per independent EPISODE (this replay, Yahoo
# daily 2006–2026) it is 5 of 14 = 36 % — the lead does not survive. Tracked forward anyway (cheap), labelled.
CORR_BREAK, CORR_RESET, CORR_N = 0.5, 0.6, 20


def corr20(g: List[float], s: List[float]) -> Optional[float]:
    if len(g) < CORR_N + 1 or len(s) < CORR_N + 1:
        return None
    rg = [g[i] / g[i - 1] - 1 for i in range(len(g) - CORR_N, len(g))]
    rs = [s[i] / s[i - 1] - 1 for i in range(len(s) - CORR_N, len(s))]
    mg, ms = sum(rg) / CORR_N, sum(rs) / CORR_N
    cov = sum((a - mg) * (b - ms) for a, b in zip(rg, rs))
    vg, vs = sum((a - mg) ** 2 for a in rg), sum((b - ms) ** 2 for b in rs)
    return round(cov / math.sqrt(vg * vs), 3) if vg and vs else None


def gs_episodes(gold: List[tuple], silver: List[tuple]) -> List[Dict]:
    """Replay: an episode starts when the 20-day correlation drops below 0.5 (after being ≥ 0.6); it records
    gold's prior 20-day trend and is graded 20 sessions later: REVERSED if gold's next 20-day move is the
    opposite sign."""
    sd = {b[0]: b[4] for b in silver}
    rows = [(b[0], b[4], sd[b[0]]) for b in gold if b[0] in sd]
    out, armed = [], False          # armed only after a NORMAL reading (≥ 0.6) is seen: a window that starts
                                    # inside a breakdown must not invent an episode dated at its sliding first day
    for i in range(CORR_N * 2, len(rows)):
        c = corr20([x[1] for x in rows[:i + 1]], [x[2] for x in rows[:i + 1]])
        if c is None:
            continue
        if armed and c < CORR_BREAK:
            prior = rows[i][1] - rows[i - CORR_N][1]
            ep = {"date": rows[i][0].isoformat(), "corr": c, "gold": rows[i][1], "prior_trend": 1 if prior > 0 else -1,
                  "state": "open", "grade_after": CORR_N}
            if i + CORR_N < len(rows):
                nxt = rows[i + CORR_N][1] - rows[i][1]
                ep.update(state="closed", reversed=(nxt > 0) != (prior > 0), gold_after=rows[i + CORR_N][1],
                          graded=rows[i + CORR_N][0].isoformat())
            out.append(ep)
            armed = False
        elif c >= CORR_RESET:
            armed = True
    return out


# ── 2. Gold yearly dev+3 / dev+4 ─────────────────────────────────────────────────────────────────
def q1_box(bars: List[tuple], year: int) -> Optional[Dict]:
    q1 = [b for b in bars if b[0].year == year and b[0].month <= 3]
    if len(q1) < 40:
        return None
    lo, hi = min(min(b[1], b[4]) for b in q1), max(max(b[1], b[4]) for b in q1)
    return {"year": year, "low": lo, "high": hi, "range": hi - lo} if hi > lo else None


def yearly_trades(bars: List[tuple], today: dt.date) -> List[Dict]:
    """Pure replay of every live anchor (this year once Q1 closed, and last year's) × level 3 / 4."""
    out = []
    for y in (today.year - 1, today.year):
        box = q1_box(bars, y)
        if not box or (y == today.year and today.month <= 3):
            continue
        start, end = dt.date(y, 4, 1), dt.date(y + 1, 12, 31)
        path = [b for b in bars if start <= b[0] <= min(end, today)]
        for k in LEVELS:
            lvl = box["low"] + k * box["range"]
            t = {"key": f"Y{y}:dev+{k}", "year": y, "k": k, "level": round(lvl, 2), "state": "waiting",
                 "box": box, "end": end.isoformat()}
            brk = next((i for i, b in enumerate(path) if b[4] > lvl), None)
            if brk is None:
                out.append(t)
                continue
            t.update(state="broken", break_date=path[brk][0].isoformat())
            fill = None
            for b in path[brk + 1:brk + 1 + RETEST_DAYS]:
                if b[3] <= lvl:
                    fill = (b, min(lvl, b[1]))             # gap below the level → filled at the open
                    break
            if not fill:
                if len(path) - brk - 1 >= RETEST_DAYS:
                    t["state"] = "no retest"
                out.append(t)
                continue
            fb, entry = fill
            stop = lvl - 0.5 * box["range"]
            risk = entry - stop
            t.update(state="open", entry=round(entry, 2), stop=round(stop, 2), risk=round(risk, 2),
                     fill_date=fb[0].isoformat(),
                     tps=[round(box["low"] + j * box["range"], 2) for j in (k + 1, k + 2)])
            best, hits = fb[2], []
            after = [b for b in path if b[0] > fb[0]]
            if fb[3] <= stop:                                # same bar → loss (conservative)
                t.update(state="closed", exit=round(stop, 2), r=-1.0, exit_date=fb[0].isoformat(), how="stopped")
                out.append(t)
                continue
            for b in after:
                if b[3] <= stop:
                    t.update(state="closed", exit=round(stop, 2), r=-1.0, exit_date=b[0].isoformat(), how="stopped")
                    break
                best = max(best, b[2])
                for j, p in enumerate(t["tps"], 1):
                    if j > len(hits) and best >= p:
                        hits.append({"tp": j, "price": p, "date": b[0].isoformat()})
            t["tp_hits"] = hits
            if t["state"] == "open" and today > end and after:
                last = after[-1]
                t.update(state="closed", exit=round(last[4], 2), r=round((last[4] - entry) / risk, 2),
                         exit_date=last[0].isoformat(), how="anchor window ended")
            elif t["state"] == "open" and after:
                t["r_now"] = round((after[-1][4] - entry) / risk, 2)
            out.append(t)
    return out


def is_forward(t: Dict) -> bool:
    return (t.get("break_date") or "") >= FORWARD_START


# ── scoreboard + text ────────────────────────────────────────────────────────────────────────────
def scoreboard(rs: List[float]) -> Dict:
    n = len(rs)
    mean = sum(rs) / n if n else None
    t = None
    if n > 2:
        sd = math.sqrt(sum((x - mean) ** 2 for x in rs) / (n - 1))
        t = round(mean / (sd / math.sqrt(n)), 2) if sd else None
    ready = bool(n >= PROMOTE_N and mean and mean > 0 and t is not None and t >= PROMOTE_T)
    return {"graded": n, "needed": PROMOTE_N, "mean_r": None if mean is None else round(mean, 2), "t": t,
            "win_pct": round(100 * sum(x > 0 for x in rs) / n) if n else None, "council_ready": ready,
            "status": "READY for a council-seat review" if ready else f"collecting: {n}/{PROMOTE_N} graded"
                      + (f", mean {mean:+.2f}R" if n else "")}


def text(rep: Dict) -> str:
    lo, yr = rep["london"], rep["yearly"]
    sl, sy = rep["score_london"], rep["score_yearly"]
    lines = ["🥇 *Gold forward desk* (shadow — forward record from " + FORWARD_START + ")",
             f"1) London breakout, HIGH-vol days: {sl['status']}" + (f" · {sl['win_pct']}% win" if sl["graded"] else "")
             + (f" · t {sl['t']}" if sl.get("t") is not None else "")]
    for t in lo["open"]:
        side = "LONG" if t["side"] > 0 else "SHORT"
        lines.append(f"   ⏳ {side} @ {t['entry']:,.2f} · stop {t['stop']:,.2f} · target {t['target']:,.2f}"
                     + (f" · best {t['mfe']:,.2f}" if t.get("mfe") is not None else ""))
    for t in lo["closed"][-3:]:
        lines.append(f"   • {t['opened'][:10]} {'LONG' if t['side'] > 0 else 'SHORT'} {london_r(t):+}R ({t['why']})")
    lines.append(f"2) Gold yearly dev+3/+4 break→retest→hold: {sy['status']}")
    for t in yr:
        tag = "" if is_forward(t) or t["state"] == "waiting" else " (before the forward start)"
        if t["state"] == "waiting":
            lines.append(f"   · {t['key']} level {t['level']:,.2f} — waiting for a daily close above")
        elif t["state"] in ("broken", "no retest"):
            lines.append(f"   · {t['key']} broke {t['break_date']} — " + ("watching for the retest of "
                         f"{t['level']:,.2f}" if t["state"] == "broken" else "no retest within 40 days") + tag)
        else:
            hits = "".join(f" · TP{h['tp']} ✅" for h in t.get("tp_hits") or [])
            icon = "⏳" if t["state"] == "open" else ("✅" if t.get("r", 0) > 0 else "❌")
            lines.append(f"   {icon} {t['key']} LONG @ {t['entry']:,.2f} · stop {t['stop']:,.2f} · TPs "
                         + "/".join(f"{p:,.0f}" for p in t["tps"]) + hits
                         + (f" · {t.get('r', t.get('r_now', 0)):+}R" if ("r" in t or "r_now" in t) else "")
                         + (f" · {t['how']}" if t.get("how") else f" · holds to {t['end']}") + tag)
    st3, gs = rep.get("score_turtle") or scoreboard([]), rep.get("gs") or {}
    lines.append(f"3) Turtle soup, trend DOWN: {st3['status']}" + (f" · {st3['win_pct']}% win" if st3["graded"] else ""))
    for t in (rep.get("turtle") or {}).get("open", []):
        lines.append(f"   ⏳ {'LONG' if t['side'] > 0 else 'SHORT'} @ {t['entry']:,.2f} · stop {t['stop']:,.2f} · exit Friday close")
    if gs:
        rec = gs.get("record") or {}
        lines.append(f"4) Gold/silver correlation breakdown: 20-day corr {gs.get('corr')} "
                     + ("⚠️ BREAKDOWN (< 0.5)" if (gs.get("corr") is not None and gs["corr"] < CORR_BREAK) else "(normal)")
                     + f" · forward episodes {rec.get('n', 0)}"
                     + (f", reversed {rec['reversed_pct']}%" if rec.get("n") else "")
                     + " · history: 74 % overlapping samples, but 5/14 = 36 % per episode (base 48 %) — unconfirmed")
        if gs.get("open"):
            e = gs["open"]
            lines.append(f"   ⏳ episode {e['date']}: gold {e['gold']:,.2f}, prior 20-day trend "
                         f"{'UP' if e['prior_trend'] > 0 else 'DOWN'} → watching for a reversal by ~{CORR_N} sessions")
    sb5 = rep.get("score_btc") or scoreboard([])
    lines.append(f"5) BTC Monday breakout (paper, not promoted): {sb5['status']}"
                 + (f" · {sb5['win_pct']}% win" if sb5["graded"] else "")
                 + " · history: PF 0.62 in 2020-25, PF 2.46 since — regime-dependent")
    for t in (rep.get("btc") or {}).get("open", []):
        lines.append(f"   ⏳ {'LONG' if t['side'] > 0 else 'SHORT'} @ {t['entry']:,.2f} · stop {t['stop']:,.2f}"
                     + (f" · target {t['target']:,.2f}" if t.get("target") else ""))
    lines.append("Cards for TP hits go to your private chat only. Nothing reaches the council or the EA.")
    return "\n".join(lines)


async def _gold_daily(n: int = 700) -> List[tuple]:
    return await _daily("XAU/USD", n)


async def _daily(symbol: str, n: int) -> List[tuple]:
    from services import broker_feed
    from services.price_pool import alt_values
    for f in (broker_feed.td_values, alt_values):
        try:
            d = await f(symbol, "1day", n)
        except Exception:
            d = None
        vals = sorted((d or {}).get("values") or [], key=lambda v: str(v["datetime"]))
        if len(vals) > min(300, n - 20):
            return [(dt.date.fromisoformat(str(v["datetime"])[:10]), float(v["open"]), float(v["high"]),
                     float(v["low"]), float(v["close"])) for v in vals]
    return []


async def run(notify: bool = False, today: Optional[dt.date] = None) -> Dict:
    from services import data_store, paper_strats
    today = today or dt.date.today()
    st, _ = await data_store.get(KEY)
    st = dict(st or {})
    claimed = set(st.get("claimed") or [])
    paper, _ = await data_store.get(paper_strats.KEY)
    lo = london_forward(dict(paper or {}))
    tu = turtle_forward(dict(paper or {}))
    bt = btc_forward(dict(paper or {}))
    bars = await _gold_daily()
    yr = yearly_trades(bars, today) if bars else []
    news, cards = [], []

    def claim(key: str) -> bool:
        if key in claimed:
            return False
        claimed.add(key)
        return True
    ladders = []
    for t in lo["open"] + lo["closed"]:
        side = "BUY" if t["side"] > 0 else "SELL"
        if claim(f"lon:{t['id']}:open"):
            rk = abs(t["entry"] - t["stop"])
            ladders.append(("XAU/USD", side, t["entry"], t["stop"], [t["entry"] + t["side"] * rk, t["target"]],
                            "Gold London breakout (HIGH vol)", f"gold:lon:{t['id']}"))
        for h in london_tps(t):
            if claim(f"lon:{t['id']}:tp{h['tp']}"):
                news.append(f"🟢 Gold London (HIGH vol) {side} @ {t['entry']:,.2f}: TP{h['tp']} {h['label']} at {h['price']:,.2f}")
                cards.append(("XAU/USD", side, t["entry"], h["price"], f"🥇 Gold London BO (shadow) — TP{h['tp']} {h['label']}"))
        if t.get("exit") is not None and claim(f"lon:{t['id']}:closed"):
            news.append(f"📏 Gold London (HIGH vol) {side} closed {london_r(t):+}R — {t['why']}")
    for t in yr:
        if not is_forward(t):
            continue
        if t["state"] in ("broken", "open", "closed", "no retest") and claim(f"yr:{t['key']}:broken"):
            news.append(f"🟠 Gold {t['key']}: daily close above {t['level']:,.2f} on {t['break_date']} — "
                        f"watching 40 days for the retest (buy limit at the level, stop ½ box below)")
        if t.get("entry") and claim(f"yr:{t['key']}:filled"):
            ladders.append(("XAU/USD", "BUY", t["entry"], t["stop"], t["tps"], f"Gold yearly {t['key']} (hold to {t['end']})",
                             f"gold:yr:{t['key']}"))
            news.append(f"🔵 Gold {t['key']} LONG filled @ {t['entry']:,.2f} on {t['fill_date']} · stop {t['stop']:,.2f}"
                        f" · TPs {'/'.join(f'{p:,.0f}' for p in t['tps'])} · holds to {t['end']}")
        for h in t.get("tp_hits") or []:
            if claim(f"yr:{t['key']}:tp{h['tp']}"):
                news.append(f"🟢 Gold {t['key']}: TP{h['tp']} (next level) {h['price']:,.2f} on {h['date']} — runner held")
                cards.append(("XAU/USD", "BUY", t["entry"], h["price"], f"🥇 Gold yearly {t['key']} (shadow) — TP{h['tp']}"))
        if t["state"] == "closed" and claim(f"yr:{t['key']}:closed"):
            news.append(f"📏 Gold {t['key']} closed {t['r']:+}R — {t['how']}")
    yr_rs = [t["r"] for t in yr if t["state"] == "closed" and is_forward(t)]
    hist = list(st.get("yearly_closed") or [])                 # anchors roll off the replay window: keep grades
    for t in yr:
        if t["state"] == "closed" and is_forward(t) and t["key"] not in [h["key"] for h in hist]:
            hist.append({"key": t["key"], "r": t["r"]})
    yr_rs = [h["r"] for h in hist]
    for t in tu["open"] + tu["closed"]:
        if claim(f"tur:{t['id']}:open"):
            rk = abs(t["entry"] - t["stop"])
            ladders.append(("XAU/USD", "BUY" if t["side"] > 0 else "SELL", t["entry"], t["stop"],
                            [t["entry"] + t["side"] * k * rk for k in (1, 2)], "Gold turtle soup (trend DOWN)",
                            f"gold:tur:{t['id']}"))
    for t in bt["open"] + bt["closed"]:
        side = "BUY" if t["side"] > 0 else "SELL"
        if claim(f"btc:{t['id']}:open"):
            rk = abs(t["entry"] - t["stop"])
            tps = [t["entry"] + t["side"] * rk] + ([t["target"]] if t.get("target") else [])
            ladders.append(("BTC/USD", side, t["entry"], t["stop"], tps, "BTC Monday breakout (paper, under review)",
                            f"btc:mon:{t['id']}"))
        if t.get("exit") is not None and claim(f"btc:{t['id']}:closed"):
            news.append(f"📏 BTC Monday breakout {side} closed {london_r(t):+}R ({t['pnl_pct']:+.2f}%) — {t['why']}")
            if (london_r(t) or 0) >= 1:
                cards.append(("BTC/USD", side, t["entry"], t["exit"], f"₿ BTC Monday breakout (shadow) — closed {london_r(t):+}R"))
    for t in tu["closed"]:
        if claim(f"tur:{t['id']}:closed"):
            news.append(f"📏 Gold turtle (trend DOWN) {'LONG' if t['side'] > 0 else 'SHORT'} closed {london_r(t):+}R — {t['why']}")
            if (london_r(t) or 0) >= 1:
                cards.append(("XAU/USD", "BUY" if t["side"] > 0 else "SELL", t["entry"], t["exit"],
                              f"🥇 Gold turtle soup (shadow) — closed {london_r(t):+}R"))
    gs = {}
    silver = await _daily("XAG/USD", 200)
    if bars and silver:
        eps = [e for e in gs_episodes(bars[-200:], silver) if e["date"] >= FORWARD_START]
        sd = {b[0]: b[4] for b in silver}
        both = [(b[4], sd[b[0]]) for b in bars if b[0] in sd]
        gs = {"corr": corr20([x[0] for x in both], [x[1] for x in both]),
              "open": next((e for e in eps if e["state"] == "open"), None)}
        closed_eps = [e for e in eps if e["state"] == "closed"]
        gs["record"] = {"n": len(closed_eps), "reversed_pct": round(100 * sum(e["reversed"] for e in closed_eps)
                                                                     / len(closed_eps)) if closed_eps else None}
        for e in eps:
            if claim(f"gs:{e['date']}:start"):
                news.append(f"⚠️ Gold/silver 20-day correlation broke down ({e['corr']}) on {e['date']} (gold trend "
                            f"{'UP' if e['prior_trend'] > 0 else 'DOWN'}). History is mixed: 74 % reversals in overlapping "
                            f"samples, only 5/14 = 36 % per episode (base 48 %). Unconfirmed — tracked, not a signal.")
            if e["state"] == "closed" and claim(f"gs:{e['date']}:graded"):
                news.append(f"📏 Gold/silver episode {e['date']}: gold trend {'REVERSED' if e['reversed'] else 'continued'} "
                            f"({e['gold']:,.2f} → {e['gold_after']:,.2f})")
    # only a run that SENDS may mark events as announced — a /goldfwd look must not swallow the alerts
    st.update(claimed=sorted(claimed) if notify else st.get("claimed") or [], yearly_closed=hist, t=time.time())
    await data_store.put(KEY, st)
    rep = {"asof": today.isoformat(), "london": lo, "yearly": yr, "score_london": scoreboard(lo["rs"]),
           "score_yearly": scoreboard(yr_rs), "turtle": tu, "score_turtle": scoreboard(tu["rs"]), "gs": gs,
           "btc": bt, "score_btc": scoreboard(bt["rs"]),
           "news": news}
    rep["text"] = text(rep)
    if notify and news:
        from services.owner_notify import send
        await send("🥇 *Gold forward desk*\n" + "\n".join(news) + "\nShadow only — /goldfwd for the board.")
    if notify and ladders:
        from services import signal_ladder
        for sym, side, e, sl, tps, src, k in ladders:          # under review → the owner's chat only
            await signal_ladder.safe_send(sym, side, e, sl, tps, src, council=False, key=k)
    if notify and cards:
        from services.flash_card import send_owner_card
        for sym, side, op, cl, note in cards:
            rep.setdefault("cards", []).append(await send_owner_card(sym, side, op, cl, note))
    return rep
