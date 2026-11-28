"""Drift watch — tells the owner when a council agent or a Spotter signal stops working
(ml4t drift-detection + regime-awareness skills).

Agents (graded on resolved shots: a FOR vote is right when TP1 came first):
    recent   last RECENT_N graded votes vs everything before them
    break    votes since BREAK_DATE (US 23×5 trading from 6-Dec-2026) vs before
    → DRIFT when the recent / post-break accuracy is ≥ DROP lower AND below 45 %

Spotter signals (re-scored on live prices, next-open → open returns):
    live IC over the last LIVE_DAYS days, direction-adjusted
    → DECAYED when it has the WRONG sign with t ≤ −1 — the signal is then left out of the
      Spotter's vote until it recovers (it stays in the library)

The daily job alerts only on NEW drift (no repeats); the morning checklist shows the count.
"""

from __future__ import annotations

import datetime as dt
import math
import time
from typing import Dict, List, Optional

from decouple import config

RECENT_N = int(config("DRIFT_RECENT_N", default="15"))
DROP = float(config("DRIFT_DROP", default="0.20"))
BREAK_DATE = str(config("DRIFT_BREAK_DATE", default="2026-12-06"))
LIVE_DAYS = int(config("DRIFT_LIVE_DAYS", default="40"))
SEEN_KEY = "drift_seen"


def _acc(rows: List[Dict]) -> float:
    right = sum(1 for r in rows if r["right"])
    return (right + 1) / (len(rows) + 2)


def _t(c: Dict) -> float:
    if c.get("t"):
        try:
            return float(c["t"])
        except (TypeError, ValueError):
            pass
    d = c.get("date")
    if isinstance(d, dt.date):
        return dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp()
    return 0.0


def agent_votes(cases: List[Dict]) -> Dict[str, List[Dict]]:
    """Per agent, time-ordered graded votes {t, right}. Cases without a time sort first."""
    out: Dict[str, List[Dict]] = {}
    for c in sorted(cases, key=_t):
        if c.get("outcome") not in ("held", "broke"):
            continue
        for agent, v in (c.get("votes") or {}).items():
            if v:
                out.setdefault(agent, []).append({"t": _t(c),
                                                  "right": (v > 0) == (c["outcome"] == "held")})
    return out


def agent_drift(cases: List[Dict], break_ts: Optional[float] = None) -> List[Dict]:
    if break_ts is None:
        break_ts = dt.datetime.fromisoformat(BREAK_DATE).replace(tzinfo=dt.timezone.utc).timestamp()
    out = []
    for agent, rows in agent_votes(cases).items():
        if len(rows) >= RECENT_N + 10:
            old, new = rows[:-RECENT_N], rows[-RECENT_N:]
            a_old, a_new = _acc(old), _acc(new)
            if a_new <= a_old - DROP and a_new < 0.45:
                out.append({"kind": "agent", "name": agent, "why": f"last {RECENT_N} votes {a_new:.0%} right "
                            f"vs {a_old:.0%} before", "key": f"agent:{agent}:recent"})
        pre = [r for r in rows if 0 < r["t"] < break_ts]
        post = [r for r in rows if r["t"] >= break_ts]
        if len(post) >= 10 and len(pre) >= 10:
            a_pre, a_post = _acc(pre), _acc(post)
            if a_post <= a_pre - DROP + 0.05 and a_post < 0.45:
                out.append({"kind": "agent", "name": agent, "why": f"since {BREAK_DATE}: {a_post:.0%} right vs "
                            f"{a_pre:.0%} before", "key": f"agent:{agent}:break"})
    return out


def signal_live_ic(sig, fwd, days: int = LIVE_DAYS) -> Dict:
    from services import signal_lab as sl
    ics = [v for v in sl.daily_ic(sig[-(days + 2):], fwd[-(days + 2):]) if v is not None]
    if len(ics) < 15:
        return {"ic": None, "t": None, "n": len(ics)}
    m = sum(ics) / len(ics)
    sd = math.sqrt(sum((x - m) ** 2 for x in ics) / (len(ics) - 1)) if len(ics) > 1 else 0
    return {"ic": round(m, 4), "t": round(m / (sd / math.sqrt(len(ics))), 2) if sd else None, "n": len(ics)}


def signal_drift(signals: List[Dict], fields) -> List[Dict]:
    from services import signal_lab as sl
    fwd = sl.forward_open_returns(fields["open"])
    out = []
    for s in signals:
        try:
            live = signal_live_ic(sl.evaluate(s["formula"], fields), fwd)
        except sl.FormulaError:
            continue
        d = s.get("direction") or 1
        if live["ic"] is not None and live["t"] is not None and live["ic"] * d < 0 and live["t"] * d <= -1:
            out.append({"kind": "signal", "name": s.get("name") or s["formula"], "formula": s["formula"],
                        "why": f"live IC {live['ic'] * d:+.3f} over {live['n']} days (was "
                               f"{abs((s.get('oos') or {}).get('ic') or 0):.3f}) — paused from the Spotter",
                        "key": f"signal:{s['formula']}"})
    return out


_cache: Dict = {"t": 0.0, "v": None}


async def decayed_formulas() -> set:
    """Formulas currently decayed (cached 6 h) — the Spotter leaves them out of its vote."""
    if _cache["v"] is not None and time.time() - _cache["t"] < 6 * 3600:
        return _cache["v"]
    v: set = set()
    try:
        from services import signal_lab as sl
        sigs = await sl.load()
        if sigs:
            _, _, fields = await sl.panel()
            v = {x["formula"] for x in signal_drift(sigs, fields)}
    except Exception:
        v = set()
    _cache.update(t=time.time(), v=v)
    return v


async def run(notify: bool = False) -> Dict:
    items: List[Dict] = []
    try:
        from services import case_library as cl, signal_tracker
        cases = [c for c in await cl.all_cases() if c.get("source") == "live"] + await signal_tracker.scoring_cases()
        items += agent_drift(cases)
    except Exception:
        pass
    try:
        from services import signal_lab as sl
        sigs = await sl.load()
        if sigs:
            _, _, fields = await sl.panel()
            items += signal_drift(sigs, fields)
    except Exception:
        pass
    _cache.update(t=time.time(), v={x["formula"] for x in items if x["kind"] == "signal"})
    from services import data_store
    seen, _ = await data_store.get(SEEN_KEY)
    seen = set(seen or [])
    new = [x for x in items if x["key"] not in seen]
    await data_store.put(SEEN_KEY, sorted({x["key"] for x in items}))     # recovered ones can alert again
    out = {"drifting": items, "new": new, "text": text(items, new)}
    if notify and new:
        from services.owner_notify import send
        out["sent"] = await send(out["text"])
    return out


def text(items: List[Dict], new: List[Dict]) -> str:
    if not items:
        return "📉 Drift watch: every agent and Spotter signal is holding up."
    lines = [f"📉 Drift watch: {len(items)} item(s) stopped working ({len(new)} new)"]
    for x in items:
        lines.append(f"{'🆕 ' if x in new else ''}{'🏛' if x['kind'] == 'agent' else '🧪'} {x['name']}: {x['why']}")
    lines.append("Agents are muted automatically once their accuracy falls below 40 %; decayed signals stop voting now.")
    return "\n".join(lines)
