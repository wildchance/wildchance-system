"""Live trades — the REAL positions and pending orders on the account (EA and phone / manual
alike), pushed by the EA with every account report (v4.72+), matched to the signal that
called them, with progress in R and milestone alerts.

Per position:  R now · distance to the stop in R · which of the signal's targets are hit ·
               the next one · $ P/L
Per pending order: distance from price · "the move ran without you" when price already went
               past the signal's TP1 without filling the limit
Alerts (Telegram, once per ticket + milestone):
  filled · +1R reached (manual trades: take the partial + move the stop to breakeven — the
  EA does this itself for its own trades) · within 0.2R of the stop · stop at breakeven ·
  closed (last P/L) · limit order bypassed
"""

from __future__ import annotations

import time
from typing import Dict, List, Optional

KEY = "live_trades_state"


def canon(sym: str) -> str:
    """Broker name → tracker name: 'NZDUSD.m' / 'nzdusd' → 'NZD/USD'; indices / metals unchanged-ish."""
    s = "".join(ch for ch in str(sym).upper() if ch.isalnum())
    for base in ("XAUUSD", "XAGUSD", "BTCUSD", "ETHUSD"):
        if s.startswith(base):
            return f"{base[:3]}/{base[3:]}"
    if len(s) >= 6 and s[:6].isalpha() and s[:6] not in ("NAS100", "SPX500", "US30", "GER40", "UK100"):
        return f"{s[:3]}/{s[3:6]}"
    return s


def link(pos: Dict, signals: List[Dict]) -> Optional[Dict]:
    """The tracker signal behind a position / order: same market + side, nearest entry."""
    sym, side = canon(pos["symbol"]), pos.get("side") or ("BUY" if "BUY" in pos.get("type", "") else "SELL")
    cands = [s for s in signals if s.get("symbol") == sym and s.get("side") == side
             and s.get("result") in ("open", "win", "loss", "breakeven")]
    if not cands:
        return None
    return min(cands, key=lambda s: (s.get("result") != "open", abs(s["entry"] - pos["entry"])))


def progress(pos: Dict, sig: Optional[Dict]) -> Dict:
    d = 1 if pos["side"] == "BUY" else -1
    e, px, sl = pos["entry"], pos.get("price") or pos["entry"], pos.get("sl") or 0.0
    plan_sl = sl if sl else (sig or {}).get("stop")
    risk = abs(e - plan_sl) if plan_sl else None
    at_be = bool(sl) and d * (sl - e) >= 0
    if at_be and sig:                                      # stop at BE: measure R against the planned stop
        risk = abs(e - sig["stop"])
    r_now = round(d * (px - e) / risk, 2) if risk else None
    to_sl = round(d * (px - sl) / risk, 2) if risk and sl else None
    tps = list((sig or {}).get("targets") or ([pos["tp"]] if pos.get("tp") else []))
    hit = [i + 1 for i, t in enumerate(tps) if d * (px - t) >= 0]
    nxt = next((t for t in tps if d * (t - px) > 0), None)
    return {"r_now": r_now, "to_sl_r": to_sl, "at_be": at_be, "tps": tps, "tp_hit": hit, "next_tp": nxt,
            "next_tp_r": round(d * (nxt - e) / risk, 2) if nxt and risk else None}


def order_progress(o: Dict, sig: Optional[Dict]) -> Dict:
    px, lim = o.get("price"), o["entry"]
    side = "BUY" if "BUY" in o["type"] else "SELL"
    d = 1 if side == "BUY" else -1
    dist = round(100 * (lim / px - 1), 3) if px else None
    ran = False
    if sig and sig.get("targets") and px:
        ran = d * (px - sig["targets"][0]) >= 0                # price already beyond TP1, limit never filled
    return {"side": side, "dist_pct": dist, "ran_without_fill": ran}


def milestones(prev: Dict, positions: List[Dict], orders: List[Dict], prog: Dict[int, Dict],
               oprog: Dict[int, Dict]) -> List[str]:
    """Pure: compare with the last state → event lines; updates ``prev`` in place."""
    ev: List[str] = []
    seen_pos = prev.setdefault("pos", {})
    seen_ord = prev.setdefault("ord", {})
    now_pos = {p["ticket"]: p for p in positions}
    now_ord = {o["ticket"]: o for o in orders}
    for t, p in now_pos.items():
        st = seen_pos.setdefault(str(t), {"flags": []})
        f, g = st["flags"], prog.get(t) or {}
        tag = f"{canon(p['symbol'])} {p['side']} {p['volume']:g} @ {p['entry']:g}"
        if "open" not in f:
            f.append("open")
            if prev.get("init"):
                ev.append(f"✅ filled / opened: {tag} · SL {p.get('sl') or '—'} · TP {p.get('tp') or '—'}")
        if g.get("r_now") is not None and g["r_now"] >= 1 and "1r" not in f:
            f.append("1r")
            manual = not p.get("magic")
            ev.append(f"🎯 +1R on {tag} (now {g['r_now']}R)" + (
                " — manual trade: take the partial and move the stop to breakeven" if manual else
                " — EA takes ⅓ and moves to breakeven itself"))
        if g.get("to_sl_r") is not None and g["to_sl_r"] <= 0.2 and not g.get("at_be") and "nearsl" not in f:
            f.append("nearsl")
            ev.append(f"⚠️ {tag} within {g['to_sl_r']}R of its stop {p.get('sl')}")
        if g.get("at_be") and "be" not in f:
            f.append("be")
            ev.append(f"🛡️ {tag}: stop at breakeven — risk-free now")
        st["last_profit"] = p.get("profit")
        st["tag"] = tag
    for t in [t for t in seen_pos if int(t) not in now_pos]:
        st = seen_pos.pop(t)
        if prev.get("init"):
            pl = st.get("last_profit")
            ev.append(f"🏁 closed: {st.get('tag', t)}" + (f" · last P/L ${pl:,.2f}" if pl is not None else ""))
    for t, o in now_ord.items():
        st = seen_ord.setdefault(str(t), {"flags": []})
        g = oprog.get(t) or {}
        tag = f"{canon(o['symbol'])} {o['type']} {o['volume']:g} @ {o['entry']:g}"
        st["tag"] = tag
        if g.get("ran_without_fill") and "ran" not in st["flags"]:
            st["flags"].append("ran")
            ev.append(f"🏃 {tag}: price already went past the signal's TP1 without filling — the move ran "
                      f"without you; cancel or re-plan")
    for t in [t for t in seen_ord if int(t) not in now_ord]:
        seen_ord.pop(t)                                    # filled (shows up as a position) or cancelled
    prev["init"] = True
    return ev


async def view(snap: Optional[Dict] = None) -> Dict:
    from services import account, signal_tracker
    snap = snap or account.live_snapshot()
    if not snap or "positions" not in snap:
        return {"live": False, "reason": "no live EA report with positions (EA v4.72 + owner sync key needed)"}
    sigs = await signal_tracker._load()
    pos = []
    for p in snap.get("positions") or []:
        sig = link(p, sigs)
        pos.append({**p, "market": canon(p["symbol"]), "signal": sig and {k: sig.get(k) for k in ("source", "entry", "stop", "targets", "result")},
                    **progress(p, sig)})
    ords = []
    for o in snap.get("orders") or []:
        sig = link({**o, "side": "BUY" if "BUY" in o["type"] else "SELL"}, sigs)
        ords.append({**o, "market": canon(o["symbol"]), "signal": sig and {k: sig.get(k) for k in ("source", "entry", "stop", "targets")},
                     **order_progress(o, sig)})
    return {"live": True, "as_of": snap.get("received_utc"), "equity": snap.get("equity"), "positions": pos, "orders": ords}


async def on_snapshot(snap: Dict) -> List[str]:
    """Called on every EA account push: milestone alerts for the owner."""
    if "positions" not in snap:
        return []
    from services import data_store
    v = await view(snap)
    prev, _ = await data_store.get(KEY)
    prev = dict(prev or {})
    ev = milestones(prev, snap.get("positions") or [], snap.get("orders") or [],
                    {p["ticket"]: p for p in v["positions"]}, {o["ticket"]: o for o in v["orders"]})
    prev["t"] = time.time()
    await data_store.put(KEY, prev)
    if ev:
        from services.owner_notify import send
        await send("📒 *Live trades*\n" + "\n".join(ev))
    return ev


def text(v: Dict) -> str:
    if not v.get("live"):
        return "📒 Live trades: " + v.get("reason", "no data")
    lines = [f"📒 Live trades · equity ${v.get('equity') or 0:,.2f} · {str(v.get('as_of'))[11:16]} UTC"]
    if not v["positions"] and not v["orders"]:
        lines.append("no open positions or pending orders")
    for p in v["positions"]:
        hit = ",".join(f"TP{i}" for i in p["tp_hit"]) or "none"
        lines.append(f"• {p['market']} {p['side']} {p['volume']:g} @ {p['entry']:g} → {p['price']:g} · "
                     f"{p['r_now'] if p['r_now'] is not None else '—'}R · P/L ${p['profit']:,.2f}"
                     + (" · 🛡️ BE" if p["at_be"] else f" · stop {p['to_sl_r']}R away" if p['to_sl_r'] is not None else " · ⚠️ no stop")
                     + f" · hit {hit}" + (f" · next {p['next_tp']:g} ({p['next_tp_r']}R)" if p.get("next_tp") else "")
                     + (f" · {p['signal']['source']}" if p.get("signal") else " · manual (no signal)"))
    for o in v["orders"]:
        lines.append(f"• ⏳ {o['market']} {o['type']} {o['volume']:g} @ {o['entry']:g} · price {o['price']:g} "
                     f"({o['dist_pct']:+.2f}% to fill)" + (" · 🏃 move ran without fill" if o["ran_without_fill"] else ""))
    return "\n".join(lines)
