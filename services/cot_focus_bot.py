"""COT focus bot — watches the 5 focus markets of the COT watch between the weekly COT reports.

Focus 5 (named 2 Dec 2026, before any forward data): USD/JPY (yen), USOIL (crude), USD/CAD,
NZD/USD, XAG/USD. The trade (backtest 4, docs/research/QUARTERLY_PULLBACK.md): the crowd enters a
3-year COT extreme (index ≤ 10 / ≥ 90) for the first week AND price is outside the yearly CBDR box on
the contrarian side → fade the crowd at the close, stop beyond the quarterly box + 1 × ATR20, hold 8 weeks.

Every 4 hours on weekdays it:
  • maps each market's TRIGGER ZONES — where price must be (beyond the yearly box) for each COT side,
    the quarterly box, and the stop a new trade would get;
  • flags PRIMED markets — COT within 10 points of an extreme AND price in (or within 0.5 ATR of) the
    matching zone: Friday's report could fire an event;
  • follows OPEN shadow trades daily — R now, stop touched (graded −1R at once), +1R / +2R, 8 weeks due;
  • keeps the promotion scoreboard: council upgrade needs ≥ 60 graded focus events, mean R > 0, t ≥ 2.
Shadow only. Nothing here reaches the council or the EA.
"""
import datetime as dt
import math
import time
from typing import Dict, List, Optional

from services import cot_watch as cw

KEY_ALERTS, KEY_LAST = "cot_focus_alerts", "cot_focus_last"
PRIME_POINTS = 10          # COT index within this many points of the threshold
NEAR_ATR = 0.5             # price within this many ATR of the zone edge
PROMOTE_N, PROMOTE_T = 60, 2.0


def zones(market: str, bars: List[tuple], today: dt.date) -> Optional[Dict]:
    """Trigger zones in the traded pair's own prices. ``crowd_short`` = where price must be if the crowd
    turns most-short (fade = long the futures), ``crowd_long`` the mirror."""
    _, symbol, inv = cw.MARKETS[market]
    yb = cw.box_position(bars, today)
    if not yb:
        return None
    qb = cw.quarter_box(bars, today)
    a = cw.atr20(bars)
    lo, hi = yb["low"], yb["high"]
    # futures long (crowd short) = pair BUY, unless the pair is USD/xxx (inverted) → pair SELL
    side_cs, side_cl = ("SELL", "BUY") if inv else ("BUY", "SELL")

    def zone(side):
        edge = lo if side == "BUY" else hi
        return {"trade": f"{side} {symbol}", "side": side, "edge": edge,
                "rule": f"price {'≤' if side == 'BUY' else '≥'} {edge:.5g} (yearly box {'low' if side == 'BUY' else 'high'})"}
    return {"symbol": symbol, "yearly": {"low": lo, "high": hi, "year": yb["year"], "pos": yb["pos"]},
            "quarter": qb, "atr": a, "crowd_short": zone(side_cs), "crowd_long": zone(side_cl)}


def in_zone(z: Dict, price: float) -> bool:
    return price <= z["edge"] if z["side"] == "BUY" else price >= z["edge"]


def gap_atr(z: Dict, price: float, atr: Optional[float]) -> Optional[float]:
    """How far price is from entering the zone, in ATR (0 = inside)."""
    if not atr:
        return None
    d = (price - z["edge"]) if z["side"] == "BUY" else (z["edge"] - price)
    return round(max(0.0, d) / atr, 2)


def assess(market: str, idx: Optional[float], price: float, zs: Dict, open_trade: Optional[Dict]) -> Dict:
    out = {"market": market, "symbol": zs["symbol"], "index": idx, "price": price, "state": "idle", "notes": []}
    for crowd, z in (("short", zs["crowd_short"]), ("long", zs["crowd_long"])):
        need = None if idx is None else (idx - cw.TH) if crowd == "short" else ((100 - cw.TH) - idx)
        g = gap_atr(z, price, zs["atr"])
        z = {**z, "cot_points_away": None if need is None else round(max(0.0, need), 1), "price_gap_atr": g,
             "price_in_zone": in_zone(z, price)}
        out[f"crowd_{crowd}"] = z
        if need is not None and need <= 0:
            if out["state"] != "primed":
                out["state"] = "at extreme" + (" + in zone" if z["price_in_zone"] else "")
            out["notes_extreme"] = (f"crowd {crowd} already at the extreme — this week's event (if any) is "
                                    f"recorded by the COT watch; a NEW event needs the index to leave and re-enter")
        elif need is not None and need <= PRIME_POINTS and g is not None and g <= NEAR_ATR:
            out["state"] = "primed"
            out["notes"].append(f"PRIMED: crowd {crowd} {need:.0f} pts from the extreme, price "
                                + ("in zone" if g == 0 else f"{g} ATR from zone") + f" → {z['trade']} could fire on Friday's COT")
    if zs.get("quarter") and zs.get("atr"):
        for k in ("crowd_short", "crowd_long"):
            p = cw.trade_plan(out[k]["side"], price, zs["quarter"], zs["atr"])
            out[k]["stop_if_now"] = p and round(p["stop"], 6)
    if open_trade:
        out["state"] = "in trade"
        sgn = 1 if open_trade["side"] == "BUY" else -1
        r = sgn * (price - open_trade["entry"]) / open_trade["risk"] if open_trade.get("risk") else None
        out["trade"] = {"side": open_trade["side"], "entry": open_trade["entry"], "stop": open_trade.get("stop"),
                        "r_now": None if r is None else round(r, 2), "exit_due": open_trade["exit_due"],
                        "tps": [round(tp_level(open_trade, k), 6) for k in TP_R] if open_trade.get("risk") else [],
                        "tp_hits": [h["tp"] for h in open_trade.get("tp_hits") or []],
                        "since": open_trade["entry_date"]}
    return out


TP_R = (1, 2, 3)            # TP1 / TP2 / TP3 = +1R / +2R / +3R — report marks; the trade still holds 8 weeks


def tp_level(b: Dict, k: int) -> float:
    return b["entry"] + (1 if b["side"] == "BUY" else -1) * k * b["risk"]


def tp_hits(b: Dict, path: List[tuple]) -> List[Dict]:
    """TP levels reached BEFORE any stop touch (oldest-first daily bars + the live price). A bar that
    touches the stop ends the walk first (conservative: daily bars cannot tell the order)."""
    if not b.get("risk"):
        return []
    sgn = 1 if b["side"] == "BUY" else -1
    hits = []
    for x in path:
        if b.get("stop") and ((x[3] <= b["stop"]) if sgn > 0 else (x[2] >= b["stop"])):
            break
        fav = x[2] if sgn > 0 else x[3]
        for k in TP_R:
            if k > len(hits) and sgn * (fav - tp_level(b, k)) >= 0:
                hits.append({"tp": k, "price": round(tp_level(b, k), 6), "date": x[0].isoformat()})
    return hits


def milestones(prev: Dict, a: Dict, today: dt.date) -> List[str]:
    """New things worth a message (each once): primed, 8 weeks due. TP hits are claimed in the book."""
    out = []
    m = a["market"]
    if a["state"] == "primed" and prev.get(m, {}).get("state") != "primed":
        out.extend(f"🟠 {m} {n}" for n in a["notes"])
    t = a.get("trade")
    if t:
        if today.isoformat() >= t["exit_due"] and not prev.get(m, {}).get("due"):
            out.append(f"⏰ {m}: {t['side']} {a['symbol']} 8 weeks up — graded on Saturday's COT run")
    return out


def scoreboard(book: List[Dict]) -> Dict:
    """Promotion check: graded focus events, mean R, t-stat (forward record only)."""
    rs = [b["r"] for b in book if b.get("market") in cw.FOCUS and b.get("status") == "closed" and "r" in b]
    n = len(rs)
    mean = sum(rs) / n if n else None
    t = None
    if n > 2:
        sd = math.sqrt(sum((x - mean) ** 2 for x in rs) / (n - 1))
        t = round(mean / (sd / math.sqrt(n)), 2) if sd else None
    ready = bool(n >= PROMOTE_N and mean and mean > 0 and t is not None and t >= PROMOTE_T)
    return {"graded": n, "needed": PROMOTE_N, "mean_r": None if mean is None else round(mean, 2), "t": t,
            "council_ready": ready,
            "status": "READY for a council-seat review" if ready else
                      f"collecting: {n}/{PROMOTE_N} graded" + (f", mean {mean:+.2f}R" if n else "")}


def text(rep: Dict) -> str:
    sb = rep["scoreboard"]
    lines = ["🎯 *COT focus bot* — USD/JPY · USOIL · USD/CAD · NZD/USD · XAG/USD (shadow)",
             f"Council upgrade: {sb['status']}" + (f" · t {sb['t']}" if sb.get("t") is not None else "")]
    for a in rep["markets"]:
        if a.get("error"):
            lines.append(f"• {a['market']}: {a['error']}")
            continue
        idx = "—" if a["index"] is None else f"{a['index']:.0f}"
        head = f"• *{a['symbol']}* {a['price']:.5g} · COT {idx} · {a['state']}"
        lines.append(head)
        if a.get("trade"):
            t = a["trade"]
            lines.append(f"   ⏳ {t['side']} @ {t['entry']:g} · stop {t['stop']:.5g} (fixed) · {t['r_now']:+}R · due {t['exit_due']}")
            if t.get("tps"):
                lines.append("   " + " · ".join(f"TP{k} {p:.5g}" + (" ✅" if k in t["tp_hits"] else "")
                                               for k, p in zip(TP_R, t["tps"])) + " (report marks — held 8 weeks)")
        for k, lab in (("crowd_short", "if crowd turns most-SHORT"), ("crowd_long", "if crowd turns most-LONG")):
            z = a[k]
            away = "AT the extreme" if z["cot_points_away"] == 0 else f"COT {z['cot_points_away']} pts away"
            lines.append(f"   {lab} ({away}): {z['trade']} when {z['rule']}"
                         + (" ✅ in zone" if z["price_in_zone"] else f" · {z['price_gap_atr']} ATR away")
                         + (f" · stop {z['stop_if_now']:.5g}" if z.get("stop_if_now") else ""))
    lines.append("Events fire only on the weekly COT report (first week of an extreme + price in the zone).")
    return "\n".join(lines)


async def run(notify: bool = False, today: Optional[dt.date] = None) -> Dict:
    from services import data_store
    from services.signal_tracker import _last_price
    today = today or dt.date.today()
    cached = await cw.cached()
    by_m = {m["market"]: m for m in (cached.get("state") or {}).get("markets", [])}
    book = list(cached.get("book") or [])
    prev, _ = await data_store.get(KEY_LAST)
    prev = dict(prev or {})
    markets, news, changed, cards = [], [], False, []
    for m in cw.FOCUS:
        symbol = cw.MARKETS[m][1]
        bars = await cw._bars(symbol)
        zs = zones(m, bars, today) if bars else None
        if not zs:
            markets.append({"market": m, "symbol": symbol, "error": "no daily bars (EA / free pool)"})
            continue
        try:
            live = await _last_price(symbol)
        except Exception:
            live = None
        price = live or bars[-1][4]
        idx = (by_m.get(m) or {}).get("index")
        if idx is None:
            try:
                idx = cw.assess(m, await cw.history(m), bars, today)["index"]
            except Exception:
                idx = None
        open_i = next((i for i, b in enumerate(book) if b.get("market") == m and b.get("status") == "open"), None)
        if open_i is not None:                                     # daily stop check on the shadow trade
            b = book[open_i]
            after = [x for x in bars if x[0].isoformat() > b["entry_date"]]
            touched = b.get("stop") and any((x[3] <= b["stop"]) if b["side"] == "BUY" else (x[2] >= b["stop"])
                                            for x in after)
            if not touched and b.get("stop") and live:
                touched = (live <= b["stop"]) if b["side"] == "BUY" else (live >= b["stop"])
            path = after + ([(today, live, live, live, live)] if live else [])   # a live-only touch counts too
            for h in (tp_hits(b, path) if notify else []):      # a /focus look never claims a TP card
                if h["tp"] in [x["tp"] for x in b.get("tp_hits") or []]:
                    continue
                b.setdefault("tp_hits", []).append(h)          # claimed in the book BEFORE the card goes out
                await data_store.put(cw.KEY_BOOK, book)
                news.append(f"🟢 {m}: {b['side']} {symbol} TP{h['tp']} (+{h['tp']}R) at {h['price']:.5g} on {h['date']} — "
                            f"stop stays {b['stop']:.5g}, holding to {b['exit_due']}")
                cards.append((symbol, b["side"], b["entry"], h["price"],
                              f"📈 COT swing (shadow) — TP{h['tp']} (+{h['tp']}R) · {m} · held to {b['exit_due']}"))
            if touched:
                book[open_i] = cw.grade(b, price, path)
                g = book[open_i]
                news.append(f"🔴 {m}: {b['side']} {symbol} stopped — {g.get('r', -1):+}R ({g['ret_pct']:+}%)")
                changed, open_i = True, None
        a = assess(m, idx, price, zs, book[open_i] if open_i is not None else None)
        news += milestones(prev, a, today)
        t = a.get("trade") or {}
        prev[m] = {"state": a["state"], "due": bool(t and today.isoformat() >= t["exit_due"])}
        markets.append(a)
    if changed:
        await data_store.put(cw.KEY_BOOK, book)
    if notify:                                                    # a /focus look must not swallow primed alerts
        await data_store.put(KEY_LAST, prev)
    rep = {"asof": today.isoformat(), "t": time.time(), "markets": markets, "scoreboard": scoreboard(book), "news": news}
    rep["text"] = text(rep)
    if notify and news:
        from services.owner_notify import send
        await send("🎯 *COT focus bot*\n" + "\n".join(news) + "\nShadow only — /focus for the zones.")
    if notify and cards:
        from services.flash_card import send_owner_card
        for sym, side, op, cl, note in cards:                  # owner's private chat only — never the channel
            rep.setdefault("cards", []).append(await send_owner_card(sym, side, op, cl, note))
    return rep
