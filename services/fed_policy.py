"""Fed-policy filter for FX level breaks — information tag (docs/research/BREADCRUMBS_ELLIOTT_FX.md §3).

136 first breaks of yearly levels (+2 / −1) in USD pairs + DXY, 2007–2025; outcome = the next level before a
½-box fallback:
  no Fed rate change in the prior 90 days ............ 55 % reached the next level (n 58)
  Fed changed ≤ 90 days ago, break WITH the change .... 42 % (n 26)
  Fed changed ≤ 90 days ago, break AGAINST the change . 27 % (n 22)   ← fails most
  (all breaks 40 %). About 2 standard errors, 7 cells tested → a lead, not a rule.
"With the change": a hike makes USD stronger, so after a hike a break that lifts USD (USD/xxx up, xxx/USD down)
is WITH it. Shown on yearly-level cards and /fed; it never blocks or sizes a trade. Forward record: the zone
watch's taps are graded later by the research rerun, not here.
"""
import csv
import datetime as dt
import os
from typing import Dict, List, Optional

WINDOW_D = 90
ODDS = {"calm": (55, 58), "with": (42, 26), "against": (27, 22)}
CSV_2026 = os.path.join(os.path.dirname(__file__), "..", "data", "ff_history_2026.csv")


def _pct(v) -> Optional[float]:
    try:
        return float(str(v).strip().rstrip("%"))
    except (TypeError, ValueError):
        return None


def decisions() -> List[Dict]:
    """Every Fed rate decision we know (FF history 2007–2025 + the owner's 2026 paste + the live calendar)."""
    out: Dict[str, float] = {}
    try:
        from services import ff_history
        for e in ff_history.load():
            if e.get("ccy") == "USD" and e.get("event") == "Federal Funds Rate" and _pct(e.get("actual")) is not None:
                out[e["date"].isoformat()] = _pct(e["actual"])
    except Exception:
        pass
    try:
        with open(CSV_2026, encoding="utf-8") as f:
            for row in csv.reader(x for x in f if not x.startswith("#")):
                if len(row) >= 5 and row[2] == "USD" and row[3] == "Federal Funds Rate" and _pct(row[4]) is not None:
                    out[row[0]] = _pct(row[4])
    except Exception:
        pass
    try:
        from services import econ_calendar as ec
        for e in ec._events:
            if e.get("ccy") == "USD" and "Federal Funds Rate" in str(e.get("title")) and _pct(e.get("actual")) is not None:
                out[str(e.get("time_utc", ""))[:10]] = _pct(e["actual"])
    except Exception:
        pass
    return [{"date": d, "rate": r} for d, r in sorted(out.items()) if d]


def last_change(decs: List[Dict], today: dt.date) -> Optional[Dict]:
    prev = None
    last = None
    for d in decs:
        if d["date"] > today.isoformat():
            break
        gap = prev is not None and (dt.date.fromisoformat(d["date"]) - dt.date.fromisoformat(prev["date"])).days > 120
        if prev is not None and d["rate"] != prev["rate"] and not gap:     # a change across a data gap can't be dated
            last = {"date": d["date"], "from": prev["rate"], "to": d["rate"], "dir": 1 if d["rate"] > prev["rate"] else -1}
        prev = d
    if last:
        last["days_ago"] = (today - dt.date.fromisoformat(last["date"])).days
        last["active_until"] = (dt.date.fromisoformat(last["date"]) + dt.timedelta(days=WINDOW_D)).isoformat()
    return last


def usd_dir(symbol: str, up: bool) -> Optional[int]:
    """+1 if the move (price up / down) makes USD stronger, −1 weaker; None for a non-USD market."""
    s = symbol.upper().replace("/", "")
    if s in ("DXY", "USDX"):
        return 1 if up else -1
    if len(s) == 6 and s.startswith("USD"):
        return 1 if up else -1
    if len(s) == 6 and s.endswith("USD") and not s.startswith(("XAU", "XAG", "BTC", "ETH")):
        return -1 if up else 1
    return None


def tag(symbol: str, up: bool, today: Optional[dt.date] = None, decs: Optional[List[Dict]] = None) -> Optional[Dict]:
    today = today or dt.date.today()
    u = usd_dir(symbol, up)
    if u is None:
        return None
    ch = last_change(decs if decs is not None else decisions(), today)
    if not ch or ch["days_ago"] > WINDOW_D:
        state = "calm"
    else:
        state = "with" if u == ch["dir"] else "against"
    pct, n = ODDS[state]
    word = {"calm": "calm policy (no Fed change in 90 days)",
            "with": f"WITH the Fed's {'hike' if ch and ch['dir'] > 0 else 'cut'} of {ch['date'] if ch else ''}",
            "against": f"AGAINST the Fed's {'hike' if ch and ch['dir'] > 0 else 'cut'} of {ch['date'] if ch else ''}"}[state]
    return {"state": state, "pct": pct, "n": n, "text": f"a break {'up' if up else 'down'} = {word} → "
                                                       f"{pct} % reached the next level (n {n})"}


def card_lines(symbol: str, today: Optional[dt.date] = None) -> List[str]:
    """Both break directions for a yearly-level card (FX USD pairs only)."""
    decs = decisions()
    out = []
    for up in (True, False):
        t = tag(symbol, up, today, decs)
        if t:
            out.append(("🏛 " if up else "   ") + t["text"] + (" ⚠️" if t["state"] == "against" else ""))
    return out


def text(today: Optional[dt.date] = None) -> str:
    today = today or dt.date.today()
    decs = decisions()
    ch = last_change(decs, today)
    lines = ["🏛 *Fed-policy filter* (FX yearly-level breaks · lead, information only)"]
    if decs:
        lines.append(f"Last decision {decs[-1]['date']}: {decs[-1]['rate']:.2f} %")
    if ch:
        lines.append(f"Last change {ch['date']}: {ch['from']:.2f} → {ch['to']:.2f} % ({'hike' if ch['dir'] > 0 else 'cut'}) · "
                     f"{ch['days_ago']} days ago · " + ("ACTIVE until " + ch["active_until"] if ch["days_ago"] <= WINDOW_D
                                                       else "outside the 90-day window → calm"))
    try:
        from services import econ_calendar as ec
        nxt = [e for e in ec.upcoming(30, high_only=True) if "Federal Funds Rate" in str(e.get("title"))]
        if nxt:
            e = nxt[0]
            lines.append(f"Next decision {str(e.get('time_utc'))[:16]} UTC · forecast {e.get('forecast') or '—'} "
                         f"(previous {e.get('previous') or '—'}) — a change restarts the 90-day window")
    except Exception:
        pass
    lines.append("Odds (2007–2025): calm 55 % (n 58) · with the change 42 % (n 26) · AGAINST 27 % (n 22).")
    if ch and ch["days_ago"] <= WINDOW_D:
        w = "USD-strengthening" if ch["dir"] > 0 else "USD-weakening"
        lines.append(f"Now: {w} breaks are WITH the Fed; breaks the other way fail most (27 %).")
    return "\n".join(lines)
