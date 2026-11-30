"""Owner theses — Elliott-wave scenarios checked against live prices → the best current bias.

data/theses.json holds, per symbol, the owner's count and its two scenarios with four
levels that decide between them:

    floor        the low the bounce must hold (e.g. wave 5 of Z ≈ 3,487)
    pivot zone   pivot_low..pivot_high — where the bounce is expected to fail (sell OB)
    line         above it the bearish scenario is dead (channel top / plan invalidation)

Live daily bars since the thesis date decide which LEG we are in:

    close > line                      → Option 1 confirmed       long-term BUY
    close < floor before the pivot    → bounce failed early      SELL (deeper leg now)
    pivot reached, then close < floor → final leg underway       SELL
    price inside the pivot zone       → decision zone            SELL on rejection
    pivot reached, back below it      → rejected                 SELL
    otherwise                         → bounce leg               short-term BUY → pivot

The thesis leg is then combined with the system's live reads — EdgeFinder v2 score and
the Spotter (signal lab) tilt — into one bias with a conviction label.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from typing import Dict, List, Optional

from decouple import config

THESES_JSON = str(config("THESES_JSON", default="data/theses.json"))


def load(path: Optional[str] = None) -> Dict[str, Dict]:
    path = path or THESES_JSON
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        return json.load(f)


def _side_word(v: int) -> str:
    return "BUY" if v > 0 else "SELL" if v < 0 else "NEUTRAL"


def _f(v: float) -> str:
    """4,084 for gold/BTC, 105.21 for DXY/FX."""
    return f"{v:,.0f}" if abs(v) >= 1000 else f"{v:,.2f}" if abs(v) >= 10 else f"{v:.4f}"


def leg(th: Dict, bars: List[Dict], price: float) -> Dict:
    """Which leg of the thesis are we in? ``bars``: daily bars since the thesis date, oldest first."""
    lv = th["levels"]
    floor, plo, phi, line = lv["floor"], lv["pivot_low"], lv["pivot_high"], lv["line"]
    closes = [b["close"] for b in bars] + [price]
    reached = any(b["high"] >= plo for b in bars) or price >= plo
    if any(c > line for c in closes):
        return {"leg": "opt1_confirmed", "short": 1, "medium": 1,
                "text": f"closed above {_f(line)} — Option 1 confirmed: wave 5 up, look for longs"}
    broke = [i for i, c in enumerate(closes) if c < floor]
    if broke:
        if reached:
            return {"leg": "final_leg", "short": -1, "medium": -1,
                    "text": f"rejected at {_f(plo)}-{_f(phi)} and broke {_f(floor)} — final leg down underway"}
        return {"leg": "early_break", "short": -1, "medium": -1,
                "text": f"closed below {_f(floor)} before reaching {_f(plo)} — bounce failed, deeper leg now"}
    if plo <= price <= phi or (phi < price <= line):
        return {"leg": "decision", "short": 0, "medium": -1,
                "text": f"in the decision zone {_f(plo)}-{_f(line)} — sell a rejection, flip only above {_f(line)}"}
    if reached:
        return {"leg": "rejected", "short": -1, "medium": -1,
                "text": f"tagged {_f(plo)}+ and fell back — Option 2 in play, sell rallies under {_f(phi)}"}
    return {"leg": "bounce", "short": 1, "medium": -1,
            "text": f"bounce leg from {_f(floor)} toward {_f(plo)}-{_f(phi)} — buy dips above {_f(floor)}, "
                    f"then the sell zone"}


def gate_state(g: Dict, bars: List[Dict], today: dt.date) -> Dict:
    """Owner's close-gate (e.g. W1 OB 3,650: weekly close above = BUY side, below = SELL side).
    Reads the last COMPLETED week (tf W1) or month (tf MN) from daily bars {d, close}."""
    tf = str(g.get("tf", "W1")).upper()
    if str(g.get("level")).lower() == "pwh":
        return _pwh_gate(g, bars, today)
    if tf == "MN":
        key = lambda d: (d.year, d.month)                                # noqa: E731
        cur = (today.year, today.month)
    else:
        key = lambda d: tuple(d.isocalendar()[:2])                       # noqa: E731
        cur = tuple(today.isocalendar()[:2])
    last = None
    for b in sorted(bars, key=lambda b: b["d"]):
        d = dt.date.fromisoformat(str(b["d"])[:10])
        if key(d) < cur:
            last = (d, float(b["close"]))
    out = {"key": g["level"], "level": g["level"], "label": g.get("label", "gate"), "tf": tf, "note": g.get("note")}
    if not last:
        return {**out, "side": None, "text": f"{tf} {g.get('label', 'gate')} {_f(g['level'])}: no completed close yet"}
    side = 1 if last[1] > g["level"] else -1 if last[1] < g["level"] else 0
    word = {1: str(g.get("above", "BUY")).upper(), -1: str(g.get("below", "SELL")).upper(), 0: "NEUTRAL"}[side]
    return {**out, "side": side, "bias": word, "close": last[1], "close_date": last[0].isoformat(),
            "margin": round(last[1] - g["level"], 2),
            "text": f"{tf} {g.get('label', 'gate')} {_f(g['level'])}: last {tf} close {_f(last[1])} "
                    f"({last[0]:%d %b}, {last[1] - g['level']:+,.2f}) → {word} side"}


def _pwh_gate(g: Dict, bars: List[Dict], today: dt.date) -> Dict:
    """Dynamic gate: the last completed DAILY close vs the previous completed week's high.
    Above = 'above' (BUY: buys best confirmed); below = 'below' (default WAIT — not a sell)."""
    rows = sorted(({"d": dt.date.fromisoformat(str(b["d"])[:10]), "high": float(b["high"]), "close": float(b["close"])}
                   for b in bars), key=lambda r: r["d"])
    cur = tuple(today.isocalendar()[:2])
    weeks = sorted({tuple(r["d"].isocalendar()[:2]) for r in rows if tuple(r["d"].isocalendar()[:2]) < cur})
    out = {"key": "pwh", "level": None, "label": g.get("label", "PWH"), "tf": "D1", "note": g.get("note")}
    done = [r for r in rows if r["d"] < today]
    if not weeks or not done:
        return {**out, "side": None, "text": "D1 close vs PWH: not enough history yet"}
    pw = weeks[-1]
    pwh = max(r["high"] for r in rows if tuple(r["d"].isocalendar()[:2]) == pw)
    last = done[-1]
    side = 1 if last["close"] > pwh else 0
    word = str(g.get("above", "BUY")).upper() if side else str(g.get("below", "WAIT")).upper()
    return {**out, "level": round(pwh, 2), "side": side, "bias": word, "close": last["close"],
            "close_date": last["d"].isoformat(), "margin": round(last["close"] - pwh, 2),
            "text": f"D1 close vs {g.get('label', 'PWH')} {_f(pwh)}: last close {_f(last['close'])} "
                    f"({last['d']:%d %b}, {last['close'] - pwh:+,.2f}) → {word}"}


def combine(lg: Dict, edge: Optional[Dict], spot: Optional[Dict], gates: Optional[List[Dict]] = None) -> Dict:
    """Thesis short-term leg (weight 2) + EdgeFinder (|score| ≥ 3) + Spotter (|tilt| ≥ 0.34)
    + the owner's close-gates (1 each)."""
    parts = [("thesis", 2 * lg["short"])]
    if edge and edge.get("score") is not None and abs(int(edge["score"])) >= 3:
        parts.append(("edgefinder", 1 if int(edge["score"]) > 0 else -1))
    else:
        parts.append(("edgefinder", 0))
    if spot and spot.get("signals") and abs(spot.get("tilt", 0)) >= 0.34:
        parts.append(("spotter", 1 if spot["tilt"] > 0 else -1))
    else:
        parts.append(("spotter", 0))
    if gates:
        parts.append(("gates", sum(1 if g.get("bias") == "BUY" else -1 if g.get("bias") == "SELL" else 0 for g in gates)))
    total = sum(v for _, v in parts)
    agree = sum(1 for _, v in parts if v and (v > 0) == (total > 0)) if total else 0
    against = sum(1 for _, v in parts if v and total and (v > 0) != (total > 0))
    conv = "strong" if abs(total) >= 3 and not against else "moderate" if abs(total) >= 2 else \
        "weak" if total else "mixed"
    return {"bias": _side_word(total), "score": total, "conviction": conv,
            "votes": dict(parts), "agree": agree, "against": against}


def event_note(th: Dict, today: dt.date) -> Optional[str]:
    ev = th.get("event") or {}
    try:
        d = dt.date.fromisoformat(ev["date"])
    except (KeyError, ValueError, TypeError):
        return None
    days = (d - today).days
    if 0 <= days <= 2:
        return f"⚠️ {ev.get('name', 'event')} in {days} day(s) — size down, expect a spike through levels"
    if days > 2:
        return f"📅 {ev.get('name', 'event')} on {d:%d %b} ({days} days)"
    return None


def evaluate(symbol: str, th: Dict, bars: List[Dict], price: float, edge: Optional[Dict] = None,
             spot: Optional[Dict] = None, today: Optional[dt.date] = None,
             gate_bars: Optional[List[Dict]] = None) -> Dict:
    today = today or dt.date.today()
    lg = leg(th, bars, price)
    gates = [gate_state(g, gate_bars if gate_bars is not None else bars, today) for g in th.get("gates") or []]
    best = combine(lg, edge, spot, [g for g in gates if g.get("side") is not None])
    scen = []
    for s in th.get("scenarios") or []:
        state = "live"
        if s.get("horizon"):                       # long-horizon view: never flipped by the short leg
            state = "watch"
        elif lg["leg"] == "opt1_confirmed":
            state = "confirmed" if s["side"] == "BUY" else "invalidated"
        elif lg["leg"] in ("final_leg", "early_break"):
            state = "confirmed" if s["side"] == "SELL" else "invalidated"
        nxt = next((t for t in s.get("targets") or [] if (t > price if s["side"] == "BUY" else t < price)), None)
        need = [g for g in gates if g.get("key") in (s.get("needs_gate") or [])]
        conf = None
        if need:                                  # e.g. Elliott wave-5 buys need the W1 close above 3,650
            conf = all(g.get("bias") == s["side"] for g in need)
        scen.append({**s, "state": state, "next_target": nxt, "gate_ok": conf})
    return {"symbol": symbol, "price": price, "title": th.get("title"), "count": th.get("count"),
            "since": th.get("since"), "leg": lg, "medium_bias": _side_word(lg["medium"]),
            "best": best, "scenarios": scen, "event": event_note(th, today), "macro": macro(th, price),
            "gates": gates}


def macro(th: Dict, price: float) -> Optional[Dict]:
    """The owner's long-horizon map: yearly zones (distance from price) + the checks that confirm it."""
    m = th.get("macro")
    if not m:
        return None
    zones = [{**z, "pct_away": round(100 * (z["key"] / price - 1), 1),
              "inside": z["low"] <= price <= z["high"]} for z in m.get("zones") or []]
    return {"zones": zones, "checks": m.get("checks") or []}


def text(r: Dict) -> str:
    b, lg = r["best"], r["leg"]
    lines = [f"🧭 {r['symbol']} thesis · {r['price']:,.2f}",
             r.get("title") or "",
             f"Leg: {lg['text']}",
             f"Best bias now: *{b['bias']}* ({b['conviction']}) · thesis {b['votes']['thesis']:+d} · "
             f"EdgeFinder {b['votes']['edgefinder']:+d} · Spotter {b['votes']['spotter']:+d}"
             + (f" · gates {b['votes']['gates']:+d}" if "gates" in b["votes"] else ""),
             f"Medium term: {r['medium_bias']}"]
    for s in r["scenarios"]:
        icon = {"confirmed": "✅", "invalidated": "❌"}.get(s["state"], "•")
        nt = f" · next {_f(s['next_target'])}" if s.get("next_target") else ""
        gk = "" if s.get("gate_ok") is None else (" · gate ✅" if s["gate_ok"] else " · gate ❌ not confirmed")
        lines.append(f"{icon} {s['name']} ({s['state']}{nt}{gk})")
    for g in r.get("gates") or []:
        lines.append("🚦 " + g["text"] + (f" — {g['note']}" if g.get("note") else ""))
    if r.get("event"):
        lines.append(r["event"])
    m = r.get("macro")
    if m:
        for z in m["zones"]:
            lines.append(f"🗺️ {z['name']}: {z['low']:,.2f}–{z['high']:,.2f} "
                         + ("(price inside)" if z["inside"] else f"(key {z['key']:,.2f}, {z['pct_away']:+.1f}%)")
                         + f" · {z['odds']}")
        if m["checks"]:
            lines.append("Checks: " + " · ".join(m["checks"]))
    lines.append("Bias ≠ entry — trades still need a trigger + council GO.")
    return "\n".join(x for x in lines if x)


async def run(symbol: str) -> Dict:
    sym = symbol.upper().replace("/", "")
    th = load().get(sym)
    if not th:
        return {"ok": False, "reason": f"no thesis for {sym} (data/theses.json)", "have": sorted(load())}
    from services import signal_lab
    bars = await signal_lab._daily(sym, 120)
    if not bars:
        return {"ok": False, "reason": f"no live prices for {sym}"}
    since = th.get("since") or "1970-01-01"
    after = [b for b in bars if b["d"] > since]
    price = bars[-1]["close"]
    edge = spot = None
    try:
        from services import edge_v2
        edge = await edge_v2.score_for(sym)
    except Exception:
        pass
    try:
        spot = await signal_lab.spotter(sym)
    except Exception:
        pass
    return {"ok": True, **evaluate(sym, th, after, price, edge, spot, gate_bars=bars)}
