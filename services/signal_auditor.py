"""Signal auditor — checks the signal ledger against the market in real time.

Every 15 minutes it compares each open tracked signal with the live price (EA / free pool, never
TwelveData) and with the EA's real positions, and tells the owner only when something is off:
  • a price already beyond the next target or the stop that the ledger has not recorded,
  • a market whose price data is missing (the trade cannot move on the dashboard),
  • an EA position with no tracked signal, or a filled signal with no EA position.
The dashboard line it prints is the same count the terminal shows.
"""
import time
from typing import Dict, List, Optional

KEY = "signal_auditor"


def headline(s: Dict) -> str:
    return (f"{s['open']} open ({s['running_tp']} past TP1) · {s['wins']} W / {s['losses']} L / "
            f"{s['breakeven']} BE · {s['tp_hits']} TP hits · {s['pips']:+} pips")


def issues(rows: List[Dict], prices: Dict[str, Optional[float]], last_check: Dict[str, Dict],
           positions: Optional[List[Dict]] = None, now: Optional[float] = None) -> List[str]:
    from services.signal_tracker import _pips
    now = now or time.time()
    out = []
    for r in [x for x in rows if x.get("result") == "open"]:
        sym, px = r["symbol"], prices.get(r["symbol"])
        sgn = 1 if r["side"] == "BUY" else -1
        tag = f"{sym} {r['side']} @ {r['entry']:g} (`{str(r.get('id', ''))[:6]}`)"
        lc = last_check.get(sym)
        if px is None:
            out.append(f"⚠️ {tag}: no live price — cannot verify")
            continue
        if lc and lc.get("bars") == 0 and now - lc.get("t", 0) < 3600:
            out.append(f"⚠️ {tag}: no bars on the last check — live-price check only")
        if not r.get("filled"):
            continue
        k = len(r.get("hits") or [])
        if k < len(r["targets"]) and (px - r["targets"][k]) * sgn >= 0:
            out.append(f"❗ {tag}: price {px:g} is beyond TP{k + 1} {r['targets'][k]:g} — not recorded yet")
        if (px - r.get("stop_now", r["stop"])) * sgn <= 0:
            out.append(f"❗ {tag}: price {px:g} is through the stop {r.get('stop_now', r['stop']):g} — not closed yet")
    if positions is not None:
        from services.live_trades import canon
        open_sigs = [x for x in rows if x.get("result") == "open" and x.get("filled")]
        for p in positions:
            if not any(canon(p["symbol"]) == canon(x["symbol"]) and p.get("side", "").upper() == x["side"]
                       for x in open_sigs):
                out.append(f"🔎 EA position {p['symbol']} {p.get('side')} has no open tracked signal")
        for x in open_sigs:
            if not any(canon(p["symbol"]) == canon(x["symbol"]) for p in positions):
                out.append(f"🔎 {x['symbol']} {x['side']} @ {x['entry']:g} is open in the ledger but not on the EA account")
    return out


def text(rep: Dict) -> str:
    lines = [f"🧾 *Signal auditor* — {rep['headline']}"]
    lines += rep["issues"] or ["✅ ledger matches live prices — nothing to fix"]
    for r in rep.get("open", []):
        lines.append(f"• {r}")
    return "\n".join(lines)


async def run(notify: bool = False) -> Dict:
    from services import data_store, signal_tracker as st
    rows = await st._load()
    rows = [r for r in rows if r.get("id") != "audit-marker"]
    syms = sorted({r["symbol"] for r in rows if r.get("result") == "open"})
    prices = {s: await st._last_price(s) for s in syms}
    positions = None
    try:
        from services import account
        snap = account.live_snapshot()
        if snap and "positions" in snap:
            positions = snap.get("positions") or []
    except Exception:
        positions = None
    iss = issues(rows, prices, st.LAST_CHECK, positions)
    s = st.summarise(rows)
    opens = []
    for r in [x for x in rows if x.get("result") == "open"]:
        hits = ",".join(f"TP{h['tp']}" for h in r.get("hits") or []) or "no TP yet"
        px = prices.get(r["symbol"])
        opens.append(f"{r['symbol']} {r['side']} @ {r['entry']:g} · {hits} · now {px if px is not None else '—'}"
                     + (" · ✍️ audited" if r.get("manual") else ""))
    rep = {"headline": headline(s), "issues": iss, "open": opens, "summary": s, "ea_book": positions is not None}
    rep["text"] = text(rep)
    if notify:
        state, _ = await data_store.get(KEY)
        state = dict(state or {})
        sig = "|".join(sorted(iss))
        if iss and sig != state.get("sig"):
            from services.owner_notify import send
            await send(rep["text"])
        state.update(sig=sig, t=time.time())
        await data_store.put(KEY, state)
    return rep
