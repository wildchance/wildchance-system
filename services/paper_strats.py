"""Paper strategies found by the 29-Nov "overlooked combinations" search (backtest-first).

Each strategy is a pure replay over completed 30-min bars (New York time). Every run replays the
recent window, so there is no fragile incremental state: trades are identified by their entry
time, new opens / closes are carded to the owner, closed trades go to a per-strategy ledger.
The first run only marks what exists (no cards, empty ledger) — warm-up.

  gold_london_bo   Gold · London (02:00–05:00 NY) 30-min close outside the Asian box
                   (19:00–24:00 NY), either side · stop: the other side of the box ·
                   target: +2 box ranges · flat 16:00 NY.
                   1 y: 192 trades · 55 % win · +0.15 % · PF 1.56 · t +2.27 · max DD −5.5 % (research);
                   this engine over the full year: 226 · 53 % · +0.12 % · PF 1.42
                   (the classic "Judas swing" FADE of the same move lost: 8 % win, t −7)
  gold_turtle      Gold · Mon–Wed daily bar trades through LAST week's low (high) and closes back
                   inside → long (short) · stop: that bar's extreme · exit Friday close.
                   1 y: 24 trades · 50 % win · +0.81 % · PF 2.40 · t +1.71 · max DD −3.0 % (research);
                   this engine over the full year: 27 · 52 % · +0.79 % · PF 2.45
  btc_monday_bo    BTC · Tue–Thu 30-min close beyond Monday's high (low) WITH the daily trend
                   (close > SMA20 > SMA60) · stop: the other side of Monday · target: Sunday CBDR
                   (14:00–20:00 NY) +2 SD · else exit Friday 16:00.
                   1 y: 18 trades · 50 % win · +1.57 % · PF 2.36 · t +1.16 · max DD −9.2 %
~16 variants were tried in that search: promising, NOT proven → paper until ~30 trades each.
"""

from __future__ import annotations

import datetime as dt
import time
from typing import Callable, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
COST = 0.0004
KEY = "paper_strats"


def _ny(bars30: List[Dict]) -> List[Dict]:
    return [{"t": b["t"].astimezone(NY), "o": b["open"], "h": b["high"], "l": b["low"], "c": b["close"]}
            for b in sorted(bars30, key=lambda b: b["t"])]


def _days(bars: List[Dict]) -> Tuple[List[dt.date], Dict[dt.date, List[Dict]]]:
    d: Dict[dt.date, List[Dict]] = {}
    for b in bars:
        d.setdefault(b["t"].date(), []).append(b)
    return sorted(d), d


def _daily(keys, d) -> List[Dict]:
    return [{"d": k, "o": d[k][0]["o"], "h": max(x["h"] for x in d[k]), "l": min(x["l"] for x in d[k]),
             "c": d[k][-1]["c"]} for k in keys]


def trend(closes: List[float]) -> int:
    if len(closes) < 60:
        return 0
    s20, s60 = sum(closes[-20:]) / 20, sum(closes[-60:]) / 60
    c = closes[-1]
    return 1 if c > s20 > s60 else -1 if c < s20 < s60 else 0


def _trade(s, e, t0, x, t1, why, **extra) -> Dict:
    return {"id": t0.isoformat(), "side": s, "entry": e, "opened": t0.isoformat(), "exit": x,
            "closed": t1.isoformat() if t1 else None, "why": why,
            "pnl_pct": round(100 * (s * (x - e) / e - COST), 3) if x is not None else None, **extra}


# ── strategies: bars (NY, completed) → trades (closed ones have exit; an open one has exit None) ──
def gold_london_bo(bars: List[Dict], daily_hist: Optional[List[Dict]] = None) -> List[Dict]:
    keys, d = _days(bars)
    out = []
    for i in range(1, len(keys)):
        k, pk = keys[i], keys[i - 1]
        box = [b for b in d[pk] if b["t"].hour >= 19]
        if len(box) < 6:
            continue
        bh, bl = max(b["h"] for b in box), min(b["l"] for b in box)
        r = bh - bl
        if r <= 0:
            continue
        pos = None
        for b in d[k]:
            h = b["t"].hour
            if pos is None and 2 <= h < 5:
                s = 1 if b["c"] > bh else -1 if b["c"] < bl else 0
                if s:
                    pos = (s, b["c"], b["t"], bl if s > 0 else bh, bh + 2 * r if s > 0 else bl - 2 * r)
                    mfe = b["c"]
            elif pos:
                s, e, t0, stp, tgt = pos
                lv = {"stop": stp, "target": tgt}
                if (s > 0 and b["l"] <= stp) or (s < 0 and b["h"] >= stp):     # stop first (conservative)
                    out.append(_trade(s, e, t0, stp, b["t"], "stop: other side of the Asian box", mfe=mfe, **lv))
                    pos = None; break
                mfe = max(mfe, b["h"]) if s > 0 else min(mfe, b["l"])            # best price before the exit
                if (s > 0 and b["h"] >= tgt) or (s < 0 and b["l"] <= tgt):
                    out.append(_trade(s, e, t0, tgt, b["t"], "target +2 box ranges", mfe=mfe, **lv)); pos = None; break
                if h >= 16:
                    out.append(_trade(s, e, t0, b["c"], b["t"], "flat 16:00 NY", mfe=mfe, **lv)); pos = None; break
        if pos:
            out.append(_trade(pos[0], pos[1], pos[2], None, None, "open", mfe=mfe, stop=pos[3], target=pos[4]))
    return out


def gold_turtle(bars: List[Dict], daily_hist: Optional[List[Dict]] = None) -> List[Dict]:
    keys, d = _days(bars)
    D = _daily(keys, d)
    wk: Dict = {}
    for i, x in enumerate(D):
        wk.setdefault(x["d"].isocalendar()[:2], []).append(i)
    wks = sorted(wk)
    out = []
    for a, b2 in zip(wks, wks[1:]):
        prev, cur = wk[a], wk[b2]
        ph, pl = max(D[i]["h"] for i in prev), min(D[i]["l"] for i in prev)
        for i in cur:
            if D[i]["d"].weekday() > 2:
                break
            hit = [(s, ext) for s, ext, ok in ((1, D[i]["l"], D[i]["l"] < pl and D[i]["c"] > pl),
                                               (-1, D[i]["h"], D[i]["h"] > ph and D[i]["c"] < ph)) if ok]
            if not hit:
                continue
            s, stp = hit[0]
            e, t0 = D[i]["c"], d[D[i]["d"]][-1]["t"]
            res = None
            for j in [x for x in cur if x > i]:
                if (s > 0 and D[j]["l"] <= stp) or (s < 0 and D[j]["h"] >= stp):
                    res = _trade(s, e, t0, stp, d[D[j]["d"]][-1]["t"], "stop: the sweep bar's extreme", stop=stp); break
            if res is None:
                last = D[cur[-1]]
                done = last["d"].weekday() >= 4
                res = _trade(s, e, t0, last["c"] if done else None, d[last["d"]][-1]["t"] if done else None,
                             "Friday close" if done else "open", stop=stp)
            out.append(res)
            break
    return out


def btc_monday_bo(bars: List[Dict], daily_hist: Optional[List[Dict]] = None) -> List[Dict]:
    keys, d = _days(bars)
    D = _daily(keys, d)
    hist = list(daily_hist or [])
    out = []
    for i, k in enumerate(keys):
        if k.weekday() != 0:
            continue
        closes = [x["c"] for x in hist if x["d"] <= k] if hist else [x["c"] for x in D[:i + 1]]
        tr = trend(closes)
        if not tr:
            continue
        mh, ml = D[i]["h"], D[i]["l"]
        # Sunday CBDR (14:00–20:00 NY): its +2 SD extension is the weekly target (29-Nov rerun:
        # 18 trades · 83 % win · +1.98 % · PF 3.87 vs exit-Friday 50 % · +1.57 % · PF 2.36)
        sun = keys[i - 1] if i and keys[i - 1].weekday() == 6 else None
        sb = [b for b in d[sun] if 14 <= b["t"].hour < 20] if sun else []
        tgt = None
        if sb:
            sh, sl = max(b["h"] for b in sb), min(b["l"] for b in sb)
            tgt = sh + 2 * (sh - sl) if tr > 0 else sl - 2 * (sh - sl)
        pos, done = None, False
        for j in range(i + 1, min(i + 6, len(keys))):
            for b in d[keys[j]]:
                if pos is None and keys[j].weekday() <= 3:
                    if (tr > 0 and b["c"] > mh) or (tr < 0 and b["c"] < ml):
                        pos = (tr, b["c"], b["t"], ml if tr > 0 else mh)
                elif pos:
                    s, e, t0, stp = pos
                    if (s > 0 and b["l"] <= stp) or (s < 0 and b["h"] >= stp):
                        out.append(_trade(s, e, t0, stp, b["t"], "stop: other side of Monday", stop=stp, target=tgt))
                        done = True; break
                    if tgt and s * (tgt - e) > 0 and ((s > 0 and b["h"] >= tgt) or (s < 0 and b["l"] <= tgt)):
                        out.append(_trade(s, e, t0, tgt, b["t"], "target: Sunday CBDR +2 SD", stop=stp, target=tgt))
                        done = True; break
                    if keys[j].weekday() == 4 and b["t"].hour >= 16:
                        out.append(_trade(s, e, t0, b["c"], b["t"], "Friday 16:00", stop=stp, target=tgt))
                        done = True; break
            if done:
                break
        if pos and not done:
            out.append(_trade(pos[0], pos[1], pos[2], None, None, "open", stop=pos[3], target=tgt))
    return out


STRATS: Dict[str, Dict] = {
    "gold_london_bo": {"fn": gold_london_bo, "symbol": "XAUUSD", "title": "Gold London breakout of the Asian box",
                       "backtest": "226 · 53 % · +0.12 % · PF 1.42",
                       "oos": "Aug 2020–Apr 2025: 644 · 44 % · −0.05 % · PF 0.84",
                       # regime lead (docs/research/REGIME_FILTER.md): HIGH vol cone 2020–26 → 118 · 60 % ·
                       # +0.20 % · PF 1.79, positive every year; t 2.48 < 2.61 luck bar → shadow-tracked only
                       # RE-TEST 3 Dec 2026 with this live code (scripts/paper_retest.py, Binance 30m): HIGH-vol
                       # 144 · 43 % · PF 1.01 — the 118 · 60 % · PF 1.79 above does NOT reproduce
                       "filter": {"vol": "HIGH", "note": "re-test 3 Dec: 144 · 43 % · PF 1.01 — no edge (old 1.79 not reproduced)"},
                       "daily_n": 300},
    "gold_turtle": {"fn": gold_turtle, "symbol": "XAUUSD", "title": "Gold weekly turtle soup",
                    "backtest": "27 · 52 % · +0.79 % · PF 2.45",
                    "oos": "Aug 2020–Apr 2025: 111 · 32 % · −0.02 % · PF 0.97",
                    # regime lead (docs/research/REGIME_FILTER.md): gold daily trend DOWN (close < SMA20 < SMA60)
                    # → 40 · PF 2.10 (2020–26), positive before and after Apr 2025; t 1.76 → shadow-tracked only
                    "filter": {"trend": "DOWN", "note": "re-test 3 Dec: 40 · 50 % · PF 2.01, both halves positive (lead, thin)"},
                    "daily_n": 120},
    "btc_monday_bo": {"fn": btc_monday_bo, "symbol": "BTCUSD", "title": "BTC Monday range breakout (trend)",
                      "backtest": "18 · 83 % · +1.98 % · PF 3.87 (TP Sunday CBDR +2 SD)",
                      "oos": "re-test 3 Dec: 2020-08→2025-04 94 · PF 0.62 (−87 %); 2025-05→ 33 · PF 2.46 — regime-dependent"},
}


def tag_trend(trades: List[Dict], daily_hist: List[Dict]) -> List[Dict]:
    """Gold daily trend on each trade's entry day from closes strictly BEFORE that day:
    UP = close > SMA20 > SMA60 · DOWN = close < SMA20 < SMA60 · else FLAT."""
    days = sorted(daily_hist, key=lambda x: x["d"])
    for t in trades:
        d = dt.date.fromisoformat(t["opened"][:10])
        c = [x["c"] for x in days if x["d"] < d]
        if len(c) < 60:
            t["trend"] = None
            continue
        m20, m60 = sum(c[-20:]) / 20, sum(c[-60:]) / 60
        t["trend"] = "UP" if c[-1] > m20 > m60 else "DOWN" if c[-1] < m20 < m60 else "FLAT"
    return trades


def fkey(f: Dict) -> str:
    """The regime key a strategy's shadow filter uses ('vol' or 'trend')."""
    return "vol" if "vol" in f else "trend"


def tag_vol(trades: List[Dict], daily_hist: List[Dict]) -> List[Dict]:
    """Vol regime on each trade's entry day, from daily closes strictly BEFORE that day."""
    from services import vol_regime
    days = sorted(daily_hist, key=lambda x: x["d"])
    memo: Dict[dt.date, Optional[str]] = {}
    for t in trades:
        d = dt.date.fromisoformat(t["opened"][:10])
        if d not in memo:
            v = vol_regime.classify([x["c"] for x in days if x["d"] < d][-300:])
            memo[d] = v["state"] if v else None
        t["vol"] = memo[d]
    return trades


def record(closed: List[Dict]) -> Dict:
    pn = [c["pnl_pct"] for c in closed if c.get("pnl_pct") is not None]
    if not pn:
        return {"n": 0}
    wins = [x for x in pn if x > 0]
    loss = -sum(x for x in pn if x < 0)
    return {"n": len(pn), "win_pct": round(100 * len(wins) / len(pn)), "avg_pct": round(sum(pn) / len(pn), 3),
            "total_pct": round(sum(pn), 2), "pf": round(sum(wins) / loss, 2) if loss else None}


def diff(state: Dict, trades: List[Dict], warmup: bool) -> Tuple[Dict, List[Dict]]:
    """Pure: compare a fresh replay with the stored state → (new state, events to card)."""
    seen_open = set(state.get("open_ids") or [])
    carry = set(state.get("carry") or [])                 # open at warm-up: tracked from then on
    closed = {c["id"]: c for c in state.get("closed") or []}
    since = state.get("since")
    events: List[Dict] = []
    open_ids = []
    for t in trades:
        if since and t["opened"] < since and t["id"] not in carry:
            continue                                   # opened before tracking started
        if t["exit"] is None:
            open_ids.append(t["id"])
            if t["id"] not in seen_open and not warmup:
                events.append({"type": "open", **t})
        elif t["id"] not in closed:
            if not warmup:
                closed[t["id"]] = t
                events.append({"type": "close", **t})
    new = {"since": since, "carry": sorted(carry & (set(open_ids) | set(closed))), "open_ids": open_ids,
           "open_trades": [t for t in trades if t["exit"] is None and t["id"] in open_ids],   # live view (mfe)
           "closed": sorted(closed.values(), key=lambda c: c["opened"])[-500:]}
    return new, events


async def run(notify: bool = True) -> Dict:
    from services import data_store, signal_lab
    from services.gold_weekly_swing import _bars30
    allst, _ = await data_store.get(KEY)
    allst = dict(allst or {})
    out, cards = {}, []
    for name, cfg in STRATS.items():
        st = dict(allst.get(name) or {})
        warmup = not st.get("since")
        bars = _ny(await _bars30(1500, cfg["symbol"]))
        if len(bars) < 200:
            out[name] = {"ok": False, "reason": f"{len(bars)} bars"}
            continue
        hist = await signal_lab._daily(cfg["symbol"], cfg.get("daily_n", 120))
        daily_hist = [{"d": dt.date.fromisoformat(x["d"]), "c": x["close"]} for x in hist]
        trades = cfg["fn"](bars, daily_hist)
        if cfg.get("filter"):
            (tag_vol if fkey(cfg["filter"]) == "vol" else tag_trend)(trades, daily_hist)
        if warmup:                                     # mark what exists; card nothing, ledger empty
            st = {"since": dt.datetime.now(NY).isoformat(),
                  "carry": [t["id"] for t in trades if t["exit"] is None]}
        st, ev = diff(st, trades, warmup)
        allst[name] = st
        cards += [(cfg, e) for e in ev]
        out[name] = {"ok": True, "open": len(st["open_ids"]), "record": record(st["closed"]), "events": len(ev)}
    await data_store.put(KEY, allst)
    if notify and cards:
        from services.owner_notify import send
        for cfg, e in cards:
            await send(card(cfg, e, allst))
    return out


def card(cfg: Dict, e: Dict, allst: Dict) -> str:
    side = "LONG" if e["side"] > 0 else "SHORT"
    if e["type"] == "open":
        return (f"🧪 Paper strategy · {cfg['title']}\n{'🔺' if e['side'] > 0 else '🔻'} {side} @ {e['entry']:,.2f}\n"
                f"Backtest (1 y): {cfg['backtest']} — paper until ~30 trades"
                + (f"\n⚠️ Earlier years: {cfg['oos']} — the edge may belong to this regime only" if cfg.get("oos") else "")
                + (f"\n🧭 {fkey(cfg['filter'])} regime {e.get(fkey(cfg['filter'])) or '?'} — "
                   + ("inside" if e.get(fkey(cfg["filter"])) == cfg["filter"][fkey(cfg["filter"])] else "outside")
                   + f" the {cfg['filter'][fkey(cfg['filter'])]}-{fkey(cfg['filter'])} lead ({cfg['filter']['note']})"
                   if cfg.get("filter") else ""))
    return (f"🧪 Paper strategy · {cfg['title']}\nclosed {side} {e['entry']:,.2f} → {e['exit']:,.2f} = "
            f"{e['pnl_pct']:+.2f}% ({e['why']})")


def text(allst: Dict) -> str:
    lines = ["🧪 Paper strategies (found 29-Nov, paper until ~30 trades each)"]
    for name, cfg in STRATS.items():
        st = allst.get(name) or {}
        rec = record(st.get("closed") or [])
        lines.append(f"• {cfg['title']} ({cfg['symbol']}): " + (f"{len(st.get('open_ids') or [])} open · " if st else "")
                     + (f"{rec['n']} closed · {rec['win_pct']}% win · avg {rec['avg_pct']:+}% · PF {rec['pf']}"
                        if rec.get("n") else "no closed trades yet") + f" · backtest {cfg['backtest']}"
                     + (f" · ⚠️ {cfg['oos']}" if cfg.get("oos") else ""))
        f = cfg.get("filter")
        if f:
            k = fkey(f)
            sub = record([c for c in st.get("closed") or [] if c.get(k) == f[k]])
            lines.append(f"   ↳ {f[k]}-{k} only (shadow): " + (
                f"{sub['n']} closed · {sub['win_pct']}% win · PF {sub['pf']}" if sub.get("n") else "no closed trades yet")
                + f" · backtest {f['note']}")
    return "\n".join(lines)
