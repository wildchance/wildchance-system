"""Pre-FOMC brief — one line per market on the morning of a Fed decision.

Sent once, at 06:35 UTC (09:35 GMT+3), on any day the calendar holds a USD "Federal Funds Rate" release
(next: 9 Dec 2026). Per market: Elliott bias (W1 + D1, the system's own reader), the Fed-policy odds for a
break each way (services/fed_policy.py), the COT watch state, and that market's other high-impact releases
in the next 48 h. Information only — bias ≠ entry; trades still need a trigger + council GO.
Also on /fomc, /ops/fomc-brief and the VIP terminal.
"""
import datetime as dt
from typing import Dict, List, Optional

KEY = "fomc_brief_sent"
MARKETS = ["EUR/USD", "GBP/USD", "USD/JPY", "USD/CHF", "USD/CAD", "AUD/USD", "NZD/USD",
           "XAU/USD", "XAG/USD", "USOIL", "US500", "BTC/USD"]
COT_OF = {"EUR/USD": "EUR", "GBP/USD": "GBP", "USD/JPY": "JPY", "USD/CHF": "CHF", "USD/CAD": "CAD",
          "AUD/USD": "AUD", "NZD/USD": "NZD", "XAU/USD": "XAU", "XAG/USD": "XAG", "USOIL": "CL"}


def fomc_event(events: List[Dict], day: dt.date) -> Optional[Dict]:
    for e in events:
        if (e.get("ccy") == "USD" and "Federal Funds Rate" in str(e.get("title"))
                and str(e.get("time_utc", ""))[:10] == day.isoformat()):
            return e
    return None


def ccys(symbol: str) -> List[str]:
    s = symbol.upper().replace("/", "")
    if s.startswith(("XAU", "XAG", "BTC")) or s in ("USOIL", "US500"):
        return ["USD"]
    return [s[:3], s[3:6]]


def line(symbol: str, ell: Optional[Dict], cot: Optional[Dict], fed_up: Optional[Dict], fed_dn: Optional[Dict],
         events: List[Dict]) -> str:
    arrow = {1: "🟢", -1: "🔴", 0: "⚪"}
    parts = [f"{symbol}"]
    if ell and ell.get("ok"):
        b = ell.get("bias", 0)
        parts.append(f"{arrow.get(b, '⚪')} {'BUY' if b > 0 else 'SELL' if b < 0 else 'neutral'}"
                     + (" (W1+D1 aligned)" if ell.get("aligned") else "") + f" · {ell['D1']['label']}")
    else:
        parts.append("⚪ no wave read")
    if fed_up and fed_dn:
        parts.append(f"Fed: break ↑ {fed_up['pct']}% / ↓ {fed_dn['pct']}%"
                     + (" ⚠️against-side ↑" if fed_up["state"] == "against" else " ⚠️against-side ↓" if fed_dn["state"] == "against" else ""))
    if cot:
        idx = cot.get("index")
        tag = "🎯 event" if cot.get("event") else "combo" if cot.get("combo") else "extreme" if cot.get("extreme") else ""
        parts.append(f"COT {idx:.0f}" + (f" {tag}" if tag else "") if idx is not None else "COT —")
    if events:
        parts.append("events: " + ", ".join(f"{e['ccy']} {e['title']} {str(e['time_utc'])[5:16].replace('T', ' ')}"
                                            for e in events[:3]))
    return " · ".join(parts)


async def build(day: Optional[dt.date] = None) -> Dict:
    from services import cot_watch, econ_calendar as ec, elliott, fed_policy
    day = day or dt.date.today()
    await ec.ensure_loaded()
    ev = fomc_event(ec._events, day)
    nxt = [e for e in ec.upcoming(30, high_only=True) if "Federal Funds Rate" in str(e.get("title"))]
    soon = ec.upcoming(2, high_only=True)
    decs = fed_policy.decisions()
    ch = fed_policy.last_change(decs, day)
    cot_state = {m["market"]: m for m in ((await cot_watch.cached()).get("state") or {}).get("markets", [])}
    lines = []
    for s in MARKETS:
        try:
            ell = await elliott.for_symbol(s)
        except Exception:
            ell = None
        up, dn = fed_policy.tag(s, True, day, decs), fed_policy.tag(s, False, day, decs)
        evs = [e for e in soon if e.get("ccy") in ccys(s) and "Federal Funds Rate" not in str(e.get("title"))]
        lines.append(line(s, ell, cot_state.get(COT_OF.get(s, "")), up, dn, evs))
    e = ev or (nxt[0] if nxt else None)
    head = ["🏛 *Pre-FOMC brief* — " + (f"decision TODAY {str(e['time_utc'])[11:16]} UTC "
                                         f"({(dt.datetime.fromisoformat(str(e['time_utc'])[:19]) + dt.timedelta(hours=3)).strftime('%H:%M')} GMT+3)"
                                         if ev else (f"next decision {str(e['time_utc'])[:16]} UTC" if e else "no decision scheduled"))]
    if e:
        head.append(f"Forecast {e.get('forecast') or '—'} · previous {e.get('previous') or '—'}"
                    + (" → a HIKE is expected" if (fed_policy._pct(e.get("forecast")) or 0) > (fed_policy._pct(e.get("previous")) or 0)
                       else " → a CUT is expected" if (fed_policy._pct(e.get("forecast")) or 0) < (fed_policy._pct(e.get("previous")) or 0)
                       else " → hold expected"))
    if ch:
        head.append(f"Last change {ch['date']} ({'hike' if ch['dir'] > 0 else 'cut'}), "
                    + (f"window active until {ch['active_until']}" if ch["days_ago"] <= fed_policy.WINDOW_D else "window over (calm)")
                    + " — a change today restarts the 90-day window and flips the with / against odds.")
    tail = ["Fed odds: next yearly level reached after a break — calm 55 % · with the change 42 % · AGAINST 27 %.",
            "Bias ≠ entry — trades still need a trigger + council GO. No new entries into the release (blackout)."]
    return {"day": day.isoformat(), "fomc_today": bool(ev), "event": e, "lines": lines,
            "text": "\n".join(head + [""] + [f"• {x}" for x in lines] + [""] + tail)}


async def run(notify: bool = False, force: bool = False) -> Dict:
    """Morning job: send only on a decision day, once. force=True builds (and sends if notify) any day."""
    from services import data_store
    rep = await build()
    if not (rep["fomc_today"] or force):
        return {**rep, "sent": False, "reason": "no Fed decision today"}
    sent, _ = await data_store.get(KEY)
    sent = dict(sent or {})
    if notify and rep["day"] not in sent:
        sent[rep["day"]] = True
        await data_store.put(KEY, sent)
        from services.owner_notify import send
        rep["sent"] = await send(rep["text"])
    await data_store.put("fomc_brief_last", {"day": rep["day"], "text": rep["text"]})
    return rep
