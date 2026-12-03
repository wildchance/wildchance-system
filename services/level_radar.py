"""Level radar — the terminal's watch officer.

Every market's levels in one list — dealer walls (CME bulletin / vol screens, re-mapped to
spot) + yearly CBDR zones (clusters, OTE, plan, magnet) — each with a MITIGATION status
since it first appeared:

  fresh    never traded into since it appeared        → the best first-test opportunities
  tapped   traded into (n times) but never closed beyond
  broken   an hourly close beyond its far side (a ceiling closed above / a floor closed below;
           a zone closed through)

Hourly (cron, after zone_watch): new 1-hour candles (EA bars → free pool; never TwelveData)
update every status. Alerts (owner Telegram, once each):
  • APPROACH — price within APPROACH_ATR × daily ATR of a FRESH level: first test coming
  • WALLS UPDATED — a new bulletin moved the dealer walls: which are new / gone
  options watch (dealer walls):
  • FIRST TEST — a fresh wall traded into for the first time (+ the next wall beyond)
  • BREAK — an hourly close beyond a ceiling / floor (+ the next wall, or "open air")
  • PIN MAGNET — ≤ 2 days to the walls' expiry and price ≤ 0.5 ATR from the pin
  • OUTSIZED MOVE — ≥ 1.5 ATR in 24 h, with where price now sits between floor and ceiling
Each alert carries the agency desk's cached AI view; the radar also goes into the desk's
data packet. Context, not an entry — trades still need a trigger + council GO.
"""

from __future__ import annotations

import datetime as dt
import time
from typing import Dict, List, Optional

from decouple import config

KEY = "level_radar"
APPROACH_ATR = float(config("RADAR_APPROACH_ATR", default="0.5"))


def wall_kind(label: str) -> str:
    lb = label.lower()
    if "ceiling" in lb or "hedge wall" in lb:
        return "ceiling"
    if "floor" in lb or "shelf" in lb:
        return "floor"
    return "pivot"


def merge(symbol: str, walls: List[Dict], asof: Optional[str], zones: List[Dict], tol: float,
          keys: Optional[List[Dict]] = None) -> List[Dict]:
    """One list: walls (identity = key + bulletin date — their spot price drifts with the
    futures/spot ratio), yearly zones (identity = zone id) and the owner's key levels
    (data/key_levels.csv; kind 'level' — its break side is fixed when first seen)."""
    out = []
    for w in walls:
        if wall_kind(w["label"]) == "pivot" and "pain" not in w["label"].lower():
            continue                                       # closest strike / gamma gate: not a wall
        out.append({"id": f"{symbol}:wall:{w.get('key') or w['label']}:{asof}", "source": "dealer", "kind": wall_kind(w["label"]),
                    "label": w["label"], "low": w["price"] - tol, "high": w["price"] + tol, "price": w["price"]})
    for z in zones:
        out.append({"id": z["id"], "source": "yearly", "kind": z["kind"], "label": z["label"],
                    "low": z["low"], "high": z["high"], "price": (z["low"] + z["high"]) / 2})
    for k in keys or []:
        out.append({"id": f"{symbol}:key:{k['price']:g}", "source": "owner", "kind": "level", "label": k["label"],
                    "low": k["price"] - tol, "high": k["price"] + tol, "price": k["price"]})
    return out


def update(levels: List[Dict], bars: List[Dict], state: Dict, now: float) -> List[Dict]:
    """Pure. bars: new completed 1h candles {t, high, low, close} oldest first. ``state``
    {id: {status, taps, first_seen, last_tap}} is updated in place; returns the levels with status."""
    out = []
    for lv in levels:
        st = state.setdefault(lv["id"], {"status": "fresh", "taps": 0, "first_seen": now, "last_tap": None, "inside": False})
        if lv["kind"] == "level" and "side" not in st and bars:     # owner level: ceiling or floor as first seen
            st["side"] = "ceiling" if lv["low"] > bars[0]["close"] else "floor" if lv["high"] < bars[0]["close"] else None
        kind = st.get("side") or lv["kind"]
        for b in bars:
            inside = b["low"] <= lv["high"] and b["high"] >= lv["low"]
            if inside and not st.get("inside"):
                st["taps"] += 1
                st["last_tap"] = b["t"]
                if st["status"] == "fresh":
                    st["status"] = "tapped"
            st["inside"] = inside
            broke = (kind == "ceiling" and b["close"] > lv["high"]) or \
                    (kind == "floor" and b["close"] < lv["low"])
            if broke:
                st["status"] = "broken"
        out.append({**lv, **{k: st[k] for k in ("status", "taps", "last_tap", "first_seen")}})
    return out


def approaching(levels: List[Dict], price: float, atr: Optional[float], state: Dict) -> List[Dict]:
    """Fresh levels within APPROACH_ATR × ATR of price, alerted once each."""
    if not atr or not price:
        return []
    hits = []
    for lv in levels:
        if lv["status"] != "fresh":
            continue
        if lv["low"] <= price <= lv["high"]:              # already inside: that is a tap, not an approach
            st = state[lv["id"]]
            st.update(status="tapped", taps=st.get("taps", 0) + 1, inside=True)
            lv["status"] = "tapped"
            continue
        dist = lv["low"] - price if lv["low"] > price else price - lv["high"]
        if dist <= APPROACH_ATR * atr and not state[lv["id"]].get("approach_alerted"):
            state[lv["id"]]["approach_alerted"] = True
            hits.append({**lv, "dist_atr": round(dist / atr, 2)})
    return hits


def group_hits(hits: List[Dict], atr: Optional[float], gap_atr: float = 0.25) -> List[List[Dict]]:
    """Levels within gap_atr × ATR of each other → one confluence group (one alert line)."""
    if not hits:
        return []
    hs = sorted(hits, key=lambda h: h["price"])
    gap = (atr or 0) * gap_atr
    groups, cur = [], [hs[0]]
    for h in hs[1:]:
        if h["price"] - cur[-1]["price"] <= gap:
            cur.append(h)
        else:
            groups.append(cur)
            cur = [h]
    groups.append(cur)
    return groups


def approach_line(grp: List[Dict]) -> str:
    near = min(grp, key=lambda h: h["dist_atr"])
    if len(grp) == 1:
        h = grp[0]
        return f"➡️ approaching FRESH {h['source']} {h['kind']}: {h['label']} {h['price']:g} ({h['dist_atr']} ATR away) — first test"
    lo, hi = min(h["price"] for h in grp), max(h["price"] for h in grp)
    names = "; ".join(f"{h['label']} {h['price']:g}" for h in grp)
    return (f"➡️ approaching FRESH confluence {lo:g}–{hi:g} ({len(grp)} levels, nearest {near['dist_atr']} ATR) — "
            f"first test: {names}")


def wall_diff(prev: List[Dict], cur: List[Dict]) -> Dict[str, List[str]]:
    """Walls by key: new / gone / moved (> 0.2 %) between two bulletins."""
    p = {w.get("key") or w["label"]: w for w in prev}
    c = {w.get("key") or w["label"]: w for w in cur}
    new = [f"{c[k]['label']} {c[k]['price']:g}" for k in c if k not in p]
    gone = [f"{p[k]['label']} {p[k]['price']:g}" for k in p if k not in c]
    moved = [f"{c[k]['label']} {p[k]['price']:g} → {c[k]['price']:g}" for k in c
             if k in p and p[k]["price"] and abs(c[k]["price"] / p[k]["price"] - 1) > 0.002]
    return {"new": new, "gone": gone, "moved": moved}


def nearest_fresh(levels: List[Dict], price: float) -> Dict[str, Optional[Dict]]:
    fresh = [lv for lv in levels if lv["status"] == "fresh"]
    above = min((lv for lv in fresh if lv["low"] > price), key=lambda lv: lv["low"], default=None)
    below = max((lv for lv in fresh if lv["high"] < price), key=lambda lv: lv["high"], default=None)
    return {"above": above, "below": below}


# ── options watch: what the dealer walls are doing, hour by hour ──────────────────────────────
MOVE_ATR = float(config("RADAR_MOVE_ATR", default="1.5"))       # 24 h move that counts as outsized
PIN_DAYS, PIN_ATR = 2, 0.5                                        # pin magnet: ≤ 2 days to expiry, ≤ 0.5 ATR away
_MON = {m: i for i, m in enumerate(("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), 1)}


def expiry_of(label: str, today: dt.date) -> Optional[dt.date]:
    """'25Δ call — ceiling (08 Dec)' → the next 8 Dec on or after ~6 months ago."""
    import re
    m = re.search(r"\((\d{1,2}) ([A-Z][a-z]{2})\)", label or "")
    if not m or m.group(2) not in _MON:
        return None
    d = dt.date(today.year, _MON[m.group(2)], int(m.group(1)))
    return d.replace(year=d.year + 1) if (today - d).days > 180 else d


def _fmt(v: float) -> str:
    return f"{v:,.2f}" if v >= 100 else f"{v:.5f}"


def walls_around(lv: List[Dict], price: float) -> Dict[str, Optional[Dict]]:
    dealer = [x for x in lv if x["source"] == "dealer" and x["kind"] in ("ceiling", "floor")]
    above = [x for x in dealer if x["price"] > price]
    below = [x for x in dealer if x["price"] < price]
    return {"above": min(above, key=lambda x: x["price"]) if above else None,
            "below": max(below, key=lambda x: x["price"]) if below else None}


def options_events(lv: List[Dict], prev: Dict[str, Optional[str]], price: Optional[float], atr: Optional[float],
                   sst: Dict, today: dt.date, now: float) -> List[str]:
    """Pure. Dealer-wall events since the last scan: FIRST TEST (fresh → tapped), BREAK (→ broken), PIN magnet into
    expiry, OUTSIZED 24 h move. Each fires once (transitions / per expiry / per day)."""
    out: List[str] = []
    if price is None:
        return out
    dist = (lambda x: f" ({abs(x['price'] - price) / atr:.1f} ATR)") if atr else (lambda x: "")
    dealer = [x for x in lv if x["source"] == "dealer"]
    for x in dealer:
        before = prev.get(x["id"])
        if before == "fresh" and x["status"] == "tapped":
            beyond = [w for w in dealer if w["kind"] == x["kind"] and
                      ((x["kind"] == "ceiling" and w["price"] > x["price"]) or (x["kind"] == "floor" and w["price"] < x["price"]))]
            nxt = (min(beyond, key=lambda w: w["price"]) if x["kind"] == "ceiling" else max(beyond, key=lambda w: w["price"])) if beyond else None
            out.append(f"🎯 first test of {x['label']} {_fmt(x['price'])} — dealers' "
                       f"{'supply' if x['kind'] == 'ceiling' else 'demand' if x['kind'] == 'floor' else 'magnet'} level"
                       + (f"; next {x['kind']}: {nxt['label']} {_fmt(nxt['price'])}{dist(nxt)}" if nxt else ""))
        if before not in (None, "broken") and x["status"] == "broken" and x["kind"] in ("ceiling", "floor"):
            up = x["kind"] == "ceiling"
            beyond = [w for w in dealer if w["kind"] == x["kind"] and ((up and w["price"] > x["price"]) or (not up and w["price"] < x["price"]))]
            nxt = (min(beyond, key=lambda w: w["price"]) if up else max(beyond, key=lambda w: w["price"])) if beyond else None
            out.append(f"💥 {x['label']} {_fmt(x['price'])} BROKEN — hourly close {'above' if up else 'below'}"
                       + (f"; next wall {nxt['label']} {_fmt(nxt['price'])}{dist(nxt)}" if nxt else "; no wall beyond — open air"))
    pins = [x for x in dealer if "pin" in x["label"].lower() or "pain" in x["label"].lower()]
    for p in pins:
        exp = expiry_of(p["label"], today)
        key = f"{p['price']}:{exp}"
        if exp and 0 <= (exp - today).days <= PIN_DAYS and atr and abs(price - p["price"]) <= PIN_ATR * atr \
                and sst.get("pin_alerted") != key:
            sst["pin_alerted"] = key
            out.append(f"🧲 pin magnet into the {exp:%d %b} expiry: price {_fmt(price)} is "
                       f"{abs(price - p['price']) / atr:.1f} ATR from the pin {_fmt(p['price'])} — dealer hedging tends to hold it")
    hist = [h for h in (sst.get("closes") or []) if now - h[0] <= 26 * 3600]
    hist.append((now, price))
    sst["closes"] = hist[-40:]
    ago = [h for h in hist if now - h[0] >= 22 * 3600]
    if ago and atr:
        mv = price - ago[0][1]
        if abs(mv) >= MOVE_ATR * atr and sst.get("move_day") != today.isoformat():
            sst["move_day"] = today.isoformat()
            wa = walls_around(lv, price)
            where = ""
            if wa["above"] and wa["below"]:
                pos = (price - wa["below"]["price"]) / (wa["above"]["price"] - wa["below"]["price"])
                where = (f" — now {pos:.0%} of the way from {wa['below']['label']} {_fmt(wa['below']['price'])} "
                         f"to {wa['above']['label']} {_fmt(wa['above']['price'])}")
            out.append(f"⚡ outsized move: {'+' if mv > 0 else '−'}{abs(mv) / atr:.1f} ATR in 24 h ({_fmt(ago[0][1])} → {_fmt(price)})" + where)
    return out


async def _bars_since(symbol: str, since_t: Optional[str]) -> List[Dict]:
    from services import broker_feed
    from services.price_pool import alt_values
    d = None
    try:
        d = await broker_feed.td_values(symbol, "1h", 48)
    except Exception:
        d = None
    if not d or not d.get("values"):
        try:
            d = await alt_values(symbol, "1h", 48)
        except Exception:
            d = None
    out = []
    for v in sorted((d or {}).get("values") or [], key=lambda x: str(x["datetime"])):
        t = str(v["datetime"])[:19]
        if since_t and t <= since_t:
            continue
        try:
            out.append({"t": t, "high": float(v["high"]), "low": float(v["low"]), "close": float(v["close"])})
        except (KeyError, TypeError, ValueError):
            continue
    if out:                                                 # drop the forming hour (keep completed bars)
        last = dt.datetime.fromisoformat(out[-1]["t"]).replace(tzinfo=dt.timezone.utc)
        if last + dt.timedelta(hours=1) > dt.datetime.now(dt.timezone.utc):
            out = out[:-1]
    return out


def _daily_atr(daily: List, n: int = 14) -> Optional[float]:
    if len(daily) < n + 1:
        return None
    trs = [max(h - lo, abs(h - daily[i - 1][4]), abs(lo - daily[i - 1][4])) for i, (_, o, h, lo, c) in enumerate(daily) if i]
    return sum(trs[-n:]) / n


def _hourly_atr(bars: List[Dict], sst: Dict) -> Optional[float]:
    """Daily-ATR stand-in from recent 1h candles (≈ mean hourly range × √24), kept between scans."""
    if len(bars) >= 12:
        rng = sum(b["high"] - b["low"] for b in bars[-24:]) / len(bars[-24:])
        sst["atr_h"] = rng * 24 ** 0.5
    return sst.get("atr_h")


async def scan(symbol: str, state: Dict, notify: bool) -> Dict:
    from services import yearly_cbdr as yc, zone_watch
    from services.options_levels import run as opt_run
    sst = state.setdefault("_sym", {}).setdefault(symbol, {})
    bars = await _bars_since(symbol, sst.get("last_t"))
    live = bars[-1]["close"] if bars else sst.get("price")
    o = {}
    try:
        o = await opt_run(symbol, live) or {}
    except Exception:
        o = {}
    walls = [{"label": x["label"], "price": x["price"], "key": x.get("key")} for x in o.get("levels", [])] if o.get("ok") else []
    r, daily = {}, []
    from routes.yearly import DEFAULT
    if symbol in [x.strip() for x in DEFAULT.split(",")]:   # yearly zones only where the yearly card already
        try:                                              # runs — other markets would cost TwelveData credits
            r = await yc.run(symbol)
            daily = yc.cached_daily(symbol)
        except Exception:
            pass
    tol = yc.tolerance(symbol, live) if live else 0.0
    keys = []
    try:
        keys = yc.key_levels(symbol)                      # owner key levels (CSV, no fetch)
    except Exception:
        pass
    levels = merge(symbol, walls, o.get("asof"), zone_watch.zones(r) if r.get("ok") else [], tol / 3, keys)
    now = time.time()
    prev = {x["id"]: (state.get(x["id"]) or {}).get("status") for x in levels}     # before this hour's candles
    lv = update(levels, bars, state, now)
    atr = _daily_atr(daily) or _hourly_atr(bars, sst)                    # no yearly bars → ATR from 1h candles
    events: List[str] = []
    warm = not sst.get("last_t")                            # first scan of this market: learn, don't alert
    near = approaching(lv, live, atr, state)
    for grp in group_hits([] if warm else near, atr):
        events.append(approach_line(grp))
    if not warm:
        events += options_events(lv, prev, live, atr, sst, dt.date.today(), now)
    prev_asof, prev_walls = sst.get("asof"), sst.get("walls") or []
    if walls and o.get("asof") and prev_asof and o["asof"] != prev_asof:
        d = wall_diff(prev_walls, walls)
        parts = [f"{k}: " + "; ".join(v[:4]) for k, v in d.items() if v]
        if parts:
            events.append(f"🧱 dealer walls updated ({prev_asof} → {o['asof']}) — " + " · ".join(parts))
    if walls:
        sst.update(asof=o.get("asof"), walls=walls)
    if bars:
        sst.update(last_t=bars[-1]["t"], price=live)
    known = {x["id"] for x in lv}                           # forget levels that no longer exist
    for k in [k for k in state if k != "_sym" and k.startswith(f"{symbol}:") and k not in known]:
        state.pop(k, None)
    if events and notify:
        await _send(symbol, live, events)
    nf = nearest_fresh(lv, live) if live else {}
    return {"symbol": symbol, "price": live, "atr": atr, "levels": lv, "events": events,
            "fresh_above": nf.get("above"), "fresh_below": nf.get("below")}


async def _send(symbol: str, price: Optional[float], events: List[str]) -> None:
    from services.owner_notify import send
    desk = None
    try:
        from services import agency_desk
        desk = await agency_desk.cached(symbol)
    except Exception:
        pass
    lines = [f"📡 *Level radar — {symbol}*" + (f" · {price:g}" if price else "")] + events
    if desk and desk.get("consensus"):
        c = desk["consensus"]
        lines.append(f"🧑‍💼 AI desk: {c.get('bias')} ({c.get('buys', 0)} buy / {c.get('sells', 0)} sell)")
    lines.append("Context, not an entry — trigger + council GO still required. /terminal/walls · /terminal/yearly")
    await send("\n".join(lines))


def symbols() -> List[str]:
    from routes.terminal import OPTION_SYMS
    from routes.yearly import DEFAULT
    out = list(OPTION_SYMS)
    for s in DEFAULT.split(","):
        if s.strip() not in out:
            out.append(s.strip())
    return out


async def run(notify: bool = True, only: Optional[List[str]] = None) -> Dict:
    from services import data_store
    state, _ = await data_store.get(KEY)
    state = dict(state or {})
    res = {}
    for s in only or symbols():
        try:
            r = await scan(s, state, notify)
            res[s] = {"price": r["price"], "events": r["events"],
                      "fresh": sum(1 for x in r["levels"] if x["status"] == "fresh"),
                      "tapped": sum(1 for x in r["levels"] if x["status"] == "tapped"),
                      "broken": sum(1 for x in r["levels"] if x["status"] == "broken"),
                      "fresh_above": r["fresh_above"] and {k: r["fresh_above"][k] for k in ("label", "price", "kind", "source")},
                      "fresh_below": r["fresh_below"] and {k: r["fresh_below"][k] for k in ("label", "price", "kind", "source")}}
        except Exception as e:
            res[s] = {"error": type(e).__name__}
    await data_store.put(KEY, state)
    await data_store.put(KEY + "_summary", {"t": dt.datetime.now(dt.timezone.utc).isoformat(), "markets": res})
    return {"markets": res}


async def summary() -> Dict:
    from services import data_store
    v, _ = await data_store.get(KEY + "_summary")
    return dict(v or {})


async def status_of(symbol: str) -> Dict[str, Dict]:
    """{level id → status} for the terminal tables (no scan)."""
    from services import data_store
    st, _ = await data_store.get(KEY)
    return {k: v for k, v in (st or {}).items() if k != "_sym" and k.startswith(f"{symbol}:")}


def text(summ: Dict) -> str:
    m = summ.get("markets") or {}
    if not m:
        return "📡 Level radar: no scan yet (runs hourly)."
    lines = [f"📡 Level radar · {str(summ.get('t', ''))[:16]} UTC — fresh / tapped / broken · nearest FRESH level"]
    for s, r in m.items():
        if r.get("error") or r.get("price") is None:
            continue
        a, b = r.get("fresh_above"), r.get("fresh_below")
        lines.append(f"• {s} {r['price']:g}: {r['fresh']}/{r['tapped']}/{r['broken']} · "
                     + (f"▲ {a['kind']} {a['price']:g}" if a else "▲ —") + " · "
                     + (f"▼ {b['kind']} {b['price']:g}" if b else "▼ —"))
    return "\n".join(lines)
