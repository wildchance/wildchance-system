"""Zone watch — the yearly CBDR zones under watch; a Telegram alert the moment one is tapped.

Zones per market (from yearly_cbdr.run, cached 6 h):
  cluster   multi-year level clusters (✨ when inside the OTE)
  ote       the 0.618–0.786 retrace of the dominant swing
  plan      the limit plan's entry (or a "far" plan's zone) ± the cluster tolerance
  magnet    the most-crossed yearly mean ± tolerance

Hourly: the latest completed 1-hour candle (EA broker bars → free pool; never TwelveData) is
checked against every zone. A TAP is a candle that trades into a zone the previous check was
outside of → one alert (24 h cooldown per zone), stored for the /terminal/yearly overlay. The
alert carries the agency desk's latest cached view of the market (AI analysts, no live call)
and is context, not an entry: trades still need a trigger + council GO.
"""

from __future__ import annotations

import time
from typing import Dict, List, Optional

STATE_KEY = "zone_watch_state"
TOUCH_KEY = "zone_watch_touches"
COOLDOWN_H = 24


def zones(r: Dict) -> List[Dict]:
    if not r or not r.get("ok"):
        return []
    from services.yearly_cbdr import tolerance
    sym, px = r["symbol"], r.get("price")
    tol = tolerance(sym, px) or 0.0
    out = []
    for c in r.get("clusters") or []:
        out.append({"kind": "cluster", "low": c["low"], "high": c["high"],
                    "label": ("✨ " if c.get("in_ote") else "") + ", ".join(c.get("members") or [])[:80]})
    o = r.get("ote")
    if o and o.get("zone_bottom") is not None:
        out.append({"kind": "ote", "low": min(o["zone_bottom"], o["zone_top"]), "high": max(o["zone_bottom"], o["zone_top"]),
                    "label": f"OTE ({o.get('leg')} leg) 0.705 {o.get('sweet')}"})
    p = r.get("plan") or {}
    lvl = p.get("entry") if p.get("status") == "limit" else p.get("zone")
    if lvl is not None:
        out.append({"kind": "plan", "low": lvl - tol, "high": lvl + tol,
                    "label": f"{p.get('side')} {'limit' if p.get('status') == 'limit' else 'zone'} {lvl:g}"})
    m = r.get("magnet")
    if m and m.get("mean") is not None:
        out.append({"kind": "magnet", "low": m["mean"] - tol, "high": m["mean"] + tol,
                    "label": f"🧲 {m.get('year')} mean {m['mean']:g}"})
    for z in out:
        z["id"] = f"{sym}:{z['kind']}:{(z['low'] + z['high']) / 2:.6g}"
    return out


def taps(zs: List[Dict], bar: Dict, state: Dict, now: float) -> List[Dict]:
    """Pure: zones the bar trades into that were 'outside' last check (and off cooldown).
    Updates ``state`` in place: {zone_id: {"inside": bool, "alerted": ts}}."""
    hits = []
    for z in zs:
        inside = bar["low"] <= z["high"] and bar["high"] >= z["low"]
        st = state.get(z["id"]) or {"inside": None, "alerted": 0}
        if inside and st["inside"] is False and now - st["alerted"] >= COOLDOWN_H * 3600:
            hits.append(z)
            st["alerted"] = now
        st["inside"] = inside
        state[z["id"]] = st
    return hits


async def _last_bar(symbol: str) -> Optional[Dict]:
    from services import broker_feed
    from services.price_pool import alt_values
    d = None
    try:
        d = await broker_feed.td_values(symbol, "1h", 3)
    except Exception:
        d = None
    if not d or not d.get("values"):
        try:
            d = await alt_values(symbol, "1h", 3)
        except Exception:
            d = None
    vals = (d or {}).get("values") or []
    if not vals:
        return None
    v = max(vals, key=lambda x: str(x["datetime"]))          # newest
    return {"t": str(v["datetime"]), "high": float(v["high"]), "low": float(v["low"]), "close": float(v["close"])}


def card(symbol: str, z: Dict, bar: Dict, desk: Optional[Dict]) -> str:
    lines = [f"🎯 *Zone tapped — {symbol}* ({z['kind']})",
             f"{z['label']}", f"zone {z['low']:g} – {z['high']:g} · price {bar['close']:g} ({bar['t'][:16]} UTC)"]
    if desk and desk.get("consensus"):
        c = desk["consensus"]
        lines.append(f"🧑‍💼 AI desk ({desk.get('t', '')[:16]}): {c.get('bias')} — {c.get('buys', 0)} buy / {c.get('sells', 0)} sell")
        r = (desk.get("seats") or {}).get("researcher")
        if r and r.get("risk"):
            lines.append(f"   risk: {r['risk']}")
    try:
        from services import fed_policy
        lines += fed_policy.card_lines(symbol)            # FX: how breaks fare against / with the Fed (lead)
    except Exception:
        pass
    lines.append("Context, not an entry — wait for the trigger + council GO. Overlay: /terminal/yearly")
    return "\n".join(lines)


async def run(symbols: Optional[List[str]] = None, notify: bool = True) -> Dict:
    from services import data_store, yearly_cbdr as yc
    from routes.yearly import DEFAULT
    syms = symbols or [s.strip() for s in DEFAULT.split(",")]
    state, _ = await data_store.get(STATE_KEY)
    state = dict(state or {})
    touches, _ = await data_store.get(TOUCH_KEY)
    touches = list(touches or [])
    now = time.time()
    out = {}
    for s in syms:
        try:
            r = await yc.run(s)
            bar = await _last_bar(s)
        except Exception as e:
            out[s] = {"ok": False, "reason": type(e).__name__}
            continue
        if not bar:
            out[s] = {"ok": False, "reason": "no 1h bar"}
            continue
        zs = zones(r)
        hit = taps(zs, bar, state, now)
        out[s] = {"ok": True, "zones": len(zs), "tapped": [z["label"] for z in hit]}
        if not hit:
            continue
        desk = None
        try:
            from services import agency_desk
            desk = await agency_desk.cached(s)
        except Exception:
            pass
        for z in hit:
            touches.append({"symbol": s, "kind": z["kind"], "label": z["label"], "low": z["low"], "high": z["high"],
                            "price": bar["close"], "t": bar["t"], "desk": ((desk or {}).get("consensus") or {}).get("bias")})
            if notify:
                from services.owner_notify import send
                await send(card(s, z, bar, desk))
    await data_store.put(STATE_KEY, state)
    await data_store.put(TOUCH_KEY, touches[-200:])
    return {"markets": out}


async def recent(limit: int = 200) -> List[Dict]:
    from services import data_store
    v, _ = await data_store.get(TOUCH_KEY)
    return list(v or [])[-limit:]
