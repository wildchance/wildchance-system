"""Gold weekly swing — paper-tracked (owner's idea, backtested 28-Nov-2026).

Rules (New York time; the week is Monday → Friday):
  Monday      builds the map only: CBDR box 14:00–20:00 and the weekly VWAP (from Monday 00:00)
  Tue → Fri   every completed 30-min bar:
                top / bottom = today's 00:00 open ± K × ATR14 (average daily range, 14 days)
                LONG  when the bar closes above top, the daily trend is UP   (close > SMA20 > SMA60)
                      and price is above the weekly VWAP
                SHORT the mirror (trend DOWN, below VWAP); one trade per side per week
  Exit        two consecutive 30-min closes back through the weekly VWAP, or Friday's close
              (no partials, no breakeven — both cut the winners in the backtest)
  Map         Monday's box ±1/2/3 ranges: where the week usually pauses (information only)

Backtest, gold (PAXG 30-min, Oct-25 → Nov-26): 31 trades · 58 % win · +0.68 %/trade · PF 2.78 ·
t +2.1 · max DD −4.2 %. Replayed bar-by-bar through THIS engine (Tue–Fri entries only, flat
Friday 16:00 NY — the realistic version): 29 trades · 55 % win · +0.56 %/trade · PF 2.41. Promising but not proven (small n, many variants tried), so this runs on
PAPER: cards to the owner + its own graded ledger. The EA takes it only after ~30 live signals hold.
"""

from __future__ import annotations

import datetime as dt
import time
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from decouple import config

NY = ZoneInfo("America/New_York")
SYMBOL = "XAUUSD"
K = float(config("GOLD_WEEKLY_K", default="0.4"))
EXIT_BARS = 2
FRIDAY_CLOSE_H = 16                      # flat at Friday 16:00 NY (the last 30-min close before it)
KEY = "gold_weekly_swing"
COST = 0.0004


# ── pure logic (replayable) ───────────────────────────────────────────────────────
def trend(daily_closes: List[float]) -> int:
    if len(daily_closes) < 60:
        return 0
    s20, s60 = sum(daily_closes[-20:]) / 20, sum(daily_closes[-60:]) / 60
    c = daily_closes[-1]
    return 1 if c > s20 > s60 else -1 if c < s20 < s60 else 0


def atr14(day_ranges: List[float]) -> Optional[float]:
    r = day_ranges[-14:]
    return sum(r) / len(r) if len(r) == 14 else None


def week_start(t: dt.datetime) -> dt.date:
    d = t.astimezone(NY).date()
    return d - dt.timedelta(days=d.weekday())


def new_state() -> Dict:
    return {"week": None, "pv": 0.0, "vv": 0.0, "box": None, "box_bars": [], "used": [], "pos": None,
            "against": 0, "last_bar": 0, "closed": []}


def step(st: Dict, bar: Dict, day_open: float, atr: Optional[float], tr: int) -> List[Dict]:
    """Feed ONE completed 30-min bar {t (aware), open, high, low, close, volume}; returns events."""
    ev: List[Dict] = []
    t = bar["t"].astimezone(NY)
    wk = week_start(t).isoformat()
    if st["week"] != wk:                                   # new week: close leftovers, reset the map
        if st["pos"]:
            ev.append(_close(st, st["pos"].get("last", st["pos"]["entry"]), "week rolled", t))
        st.update(week=wk, pv=0.0, vv=0.0, box=None, box_bars=[], used=[], against=0)
    vol = bar.get("volume") or 0.0
    w = vol if vol > 0 else 1.0                            # no volume (FX CFD feeds) → time-weighted
    st["pv"] += (bar["high"] + bar["low"] + bar["close"]) / 3 * w
    st["vv"] += w
    vwap = st["pv"] / st["vv"]
    if t.weekday() == 0:                                   # Monday: map only
        if 14 <= t.hour < 20:
            st["box_bars"].append([bar["high"], bar["low"]])
            st["box"] = [max(x[0] for x in st["box_bars"]), min(x[1] for x in st["box_bars"])]
        return ev
    if t.weekday() > 4:
        return ev
    pos = st["pos"]
    if pos:
        pos["last"] = bar["close"]
        s = pos["side"]
        st["against"] = st["against"] + 1 if ((s > 0 and bar["close"] < vwap) or (s < 0 and bar["close"] > vwap)) else 0
        if st["against"] >= EXIT_BARS:
            ev.append(_close(st, bar["close"], f"{EXIT_BARS} closes through the weekly VWAP {vwap:,.2f}", t))
        elif t.weekday() == 4 and (t + dt.timedelta(minutes=30)).hour >= FRIDAY_CLOSE_H:
            ev.append(_close(st, bar["close"], "Friday close", t))
        else:
            add = _reentry(pos, bar, atr)
            if add:
                ev.append({"type": "add", "side": s, "price": add, "entry": pos["entry"], "t": t.isoformat(),
                           "zone": pos["add_zone"]})
        return ev
    if atr is None or not tr:
        return ev
    top, bot = day_open + K * atr, day_open - K * atr
    side = 1 if bar["close"] > top else -1 if bar["close"] < bot else 0
    if side and side == tr and side not in st["used"] and ((side > 0 and bar["close"] > vwap) or
                                                         (side < 0 and bar["close"] < vwap)):
        if t.weekday() == 4 and (t + dt.timedelta(minutes=30)).hour >= FRIDAY_CLOSE_H:
            return ev
        st["pos"] = {"side": side, "entry": bar["close"], "t": t.isoformat(), "vwap": vwap,
                     "top": top, "bottom": bot, "box": st["box"]}
        st["used"].append(side)
        st["against"] = 0
        ev.append({"type": "open", **st["pos"]})
    return ev


ADD_MIN_ATR = 0.5                       # the move since entry must be ≥ 0.5 × ATR before a re-entry
ADD_ZONE = (0.5, 0.618)                 # Fibonacci pullback of the move since entry


def _reentry(pos: Dict, bar: Dict, atr: Optional[float]) -> Optional[float]:
    """Backtested 29-Nov (gold, 1 y): adding once at the 50–61.8 % pullback of the move since entry
    made 16 adds · 56 % win · +0.88 %/add · PF 3.79 (research script); replayed through THIS engine
    18 adds · 50 % win · +0.60 %/add · PF 2.44 vs the base +0.56 % · PF 2.41 (the research script let a bar
    that made the high AND dipped count — not orderable, so the engine builds the zone from the prior
    extreme). Same edge as the base trade: a way to add size, not a better trade. One add per trade;
    it exits with the main trade. Returns the add price, or None."""
    s = pos["side"]
    ext = pos.get("ext", pos["entry"])                    # extreme BEFORE this bar: a bar that makes
    pos["ext"] = max(ext, bar["high"]) if s > 0 else min(ext, bar["low"])   # the high AND dips cannot be ordered
    if pos.get("added") or not atr:
        return None
    swing = abs(ext - pos["entry"])
    if swing < ADD_MIN_ATR * atr:
        return None
    lo, hi = ((ext - ADD_ZONE[1] * swing, ext - ADD_ZONE[0] * swing) if s > 0 else
              (ext + ADD_ZONE[0] * swing, ext + ADD_ZONE[1] * swing))
    if bar["low"] <= hi and bar["high"] >= lo:
        pos["added"] = round(hi if s > 0 else lo, 2)
        pos["add_zone"] = [round(lo, 2), round(hi, 2)]
        return pos["added"]
    return None


def _close(st: Dict, px: float, why: str, t: dt.datetime) -> Dict:
    p = st["pos"]
    pnl = p["side"] * (px - p["entry"]) / p["entry"] - COST
    rec = {"type": "close", "side": p["side"], "entry": p["entry"], "exit": px, "pnl_pct": round(100 * pnl, 3),
           "opened": p["t"], "closed": t.isoformat(), "why": why}
    if p.get("added"):                                     # the add-on exits with the main trade
        add_pnl = p["side"] * (px - p["added"]) / p["added"] - COST
        rec["add"] = {"price": p["added"], "pnl_pct": round(100 * add_pnl, 3)}
        st.setdefault("adds", []).append({"price": p["added"], "exit": px, "pnl_pct": round(100 * add_pnl, 3),
                                          "closed": t.isoformat()})
        st["adds"] = st["adds"][-500:]
    st["closed"].append(rec)
    st["closed"] = st["closed"][-500:]
    st["pos"] = None
    st["against"] = 0
    return rec


def box_map(box: Optional[List[float]], side: int) -> List[float]:
    if not box:
        return []
    hi, lo = box
    r = hi - lo
    return [round(hi + q * r, 2) for q in (1, 2, 3)] if side > 0 else [round(lo - q * r, 2) for q in (1, 2, 3)]


def record(closed: List[Dict]) -> Dict:
    pn = [c["pnl_pct"] for c in closed]
    if not pn:
        return {"n": 0}
    wins = [x for x in pn if x > 0]
    loss = -sum(x for x in pn if x < 0)
    return {"n": len(pn), "win_pct": round(100 * len(wins) / len(pn)), "avg_pct": round(sum(pn) / len(pn), 3),
            "total_pct": round(sum(pn), 2), "pf": round(sum(wins) / loss, 2) if loss else None}


# ── live (every 30 min, weekdays) ─────────────────────────────────────────────────
async def _bars30(n: int = 400, symbol: str = SYMBOL) -> List[Dict]:
    """Completed 30-min bars, oldest first: EA M15 bars rolled up, else the free pool."""
    out: List[Dict] = []
    try:
        from database.db import AsyncSessionLocal
        from services import broker_feed
        async with AsyncSessionLocal() as db:
            rows = await broker_feed.recent(db, symbol, "M15", 2 * n)
        agg: Dict[int, Dict] = {}
        for r in sorted(rows, key=lambda r: r.ts):
            ts = r.ts if r.ts.tzinfo else r.ts.replace(tzinfo=dt.timezone.utc)
            k = int(ts.timestamp()) // 1800 * 1800
            a = agg.get(k)
            if not a:
                agg[k] = {"t": dt.datetime.fromtimestamp(k, dt.timezone.utc), "open": r.open, "high": r.high,
                          "low": r.low, "close": r.close, "volume": r.volume or 0.0}
            else:
                a["high"], a["low"], a["close"] = max(a["high"], r.high), min(a["low"], r.low), r.close
                a["volume"] += r.volume or 0.0
        out = [agg[k] for k in sorted(agg)]
    except Exception:
        out = []
    if len(out) < 48:
        try:
            from services.price_pool import alt_values
            d = await alt_values(symbol, "30min", n, "UTC")
            out = []
            for v in reversed((d or {}).get("values") or []):
                t = dt.datetime.fromisoformat(str(v["datetime"])).replace(tzinfo=dt.timezone.utc)
                out.append({"t": t, "open": float(v["open"]), "high": float(v["high"]), "low": float(v["low"]),
                            "close": float(v["close"]), "volume": float(v.get("volume") or 0)})
        except Exception:
            out = []
    now = dt.datetime.now(dt.timezone.utc)
    return [b for b in sorted(out, key=lambda b: b["t"]) if b["t"] + dt.timedelta(minutes=30) <= now]


async def run(notify: bool = True) -> Dict:
    from services import data_store, signal_lab
    st, _ = await data_store.get(KEY)
    st = dict(st or new_state())
    bars = await _bars30()
    daily = await signal_lab._daily(SYMBOL, 120)
    if not bars or len(daily) < 61:
        return {"ok": False, "reason": f"data: {len(bars)} 30-min bars, {len(daily)} daily bars"}
    events: List[Dict] = []
    warmup = not st.get("last_bar")                       # first run: rebuild the map silently
    for b in bars:
        ts = int(b["t"].timestamp())
        if ts <= st.get("last_bar", 0):
            continue
        day = b["t"].astimezone(NY).date().isoformat()
        hist = [x for x in daily if x["d"] < day]            # only days completed before this bar
        if len(hist) < 60:
            continue
        today = [x for x in bars if x["t"].astimezone(NY).date().isoformat() == day]
        events += step(st, b, today[0]["open"], atr14([x["high"] - x["low"] for x in hist]),
                       trend([x["close"] for x in hist]))
        st["last_bar"] = ts
    if warmup:                                             # history is not the live paper record
        st["closed"], st["adds"], events = [], [], []
        if st.get("pos"):
            st["pos"]["found_on_start"] = True
    await data_store.put(KEY, st)
    if notify:
        from services.owner_notify import send
        for e in events:
            await send(card(e, st))
    return {"ok": True, "events": events, "position": st.get("pos"), "record": record(st.get("closed") or [])}


def card(e: Dict, st: Dict) -> str:
    if e["type"] == "add":
        return (f"🟡 Gold weekly swing (paper) RE-ENTRY {'LONG' if e['side'] > 0 else 'SHORT'} @ {e['price']:,.2f}\n"
                f"Pullback into the 50–61.8 % zone ({e['zone'][0]:,.2f}–{e['zone'][1]:,.2f}) of the move since entry "
                f"{e['entry']:,.2f} · exits with the main trade (weekly VWAP / Friday close)\n"
                f"Paper add-on — engine replay: 18 adds · 50 % win · +0.60 % avg · PF 2.44")
    if e["type"] == "open":
        side = "🔺 LONG" if e["side"] > 0 else "🔻 SHORT"
        mp = ", ".join(f"{x:,.2f}" for x in box_map(e.get("box"), e["side"])) or "—"
        return (f"🟡 Gold weekly swing (paper) {side} @ {e['entry']:,.2f}\n"
                f"Breakout of today's {'top' if e['side'] > 0 else 'bottom'} line "
                f"{(e['top'] if e['side'] > 0 else e['bottom']):,.2f} with the daily trend · weekly VWAP {e['vwap']:,.2f}\n"
                f"Stop: {EXIT_BARS} 30-min closes back through the weekly VWAP · otherwise hold to Friday's close\n"
                f"Monday box map (pauses, NOT exits): {mp}\n"
                f"Paper trade — tracking toward ~30 signals before the EA takes it.")
    rec = record(st.get("closed") or [])
    return (f"🟡 Gold weekly swing (paper) closed {'LONG' if e['side'] > 0 else 'SHORT'} {e['entry']:,.2f} → "
            f"{e['exit']:,.2f} = {e['pnl_pct']:+.2f}% ({e['why']})\n"
            f"Record: {rec.get('n', 0)} trades · {rec.get('win_pct', 0)}% win · avg {rec.get('avg_pct', 0):+}% · "
            f"PF {rec.get('pf')}")


def text(st: Dict) -> str:
    p = st.get("pos")
    rec = record(st.get("closed") or [])
    lines = ["🟡 Gold weekly swing (paper)"]
    if p:
        lines.append(f"Open: {'LONG' if p['side'] > 0 else 'SHORT'} @ {p['entry']:,.2f} since {p['t'][:16]} · "
                     f"last {p.get('last', p['entry']):,.2f} · map {', '.join(f'{x:,.2f}' for x in box_map(p.get('box'), p['side']))}")
    else:
        lines.append("No open trade" + (f" · Monday box {st['box'][1]:,.2f}–{st['box'][0]:,.2f}" if st.get("box") else ""))
    lines.append(f"Record: {rec.get('n', 0)} trades" + (f" · {rec['win_pct']}% win · avg {rec['avg_pct']:+}% · "
                                                        f"total {rec['total_pct']:+}% · PF {rec['pf']}" if rec.get("n") else ""))
    ad = record(st.get("adds") or [])
    lines.append(f"Re-entries: {ad.get('n', 0)}" + (f" · {ad['win_pct']}% win · avg {ad['avg_pct']:+}% · PF {ad['pf']}"
                                                    if ad.get("n") else "") + " (replay 18 · 50 % · +0.60 % · PF 2.44)")
    lines.append("Replay of this engine on 1 y of gold: 29 trades · 55 % win · +0.56 %/trade · PF 2.41")
    lines.append("⚠️ Same engine Aug 2020–Apr 2025 (PAXG, spot hours): 125 trades · 32 % win · −0.12 %/trade · PF 0.71"
                 " — the edge may belong to the current regime only; paper record decides")
    return "\n".join(lines)
