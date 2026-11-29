"""Risk-reward auditor — every tracked trade's plan checked before it plays out, and the
plan compared with what actually happened.

Pre-trade (attached to every signal the tracker records, shown on /rr):
  • R of each target (TP distance ÷ stop distance) — TP1 under 0.8R or a best target
    under 1.3R is flagged (costs eat thin trades)
  • reach — TP1 beyond the week's expected high / low (range map) is flagged: history
    says the week rarely travels that far
  • risk — dollars at risk on the account at the current risk % (account guard: drawdown
    brake + total open risk)

Post-trade (weekly, per engine): planned TP1 R vs the TP1 hit rate vs the realised R per
trade. "Leak" = what the plan promised at the observed hit rate minus what was banked —
large leaks mean exits / breakeven rules give back the edge.
"""

from __future__ import annotations

import time
from typing import Dict, List, Optional

MIN_TP1_R = 0.8
MIN_BEST_R = 1.3


def r_multiples(side: str, entry: float, stop: float, targets: List[float]) -> List[float]:
    risk = abs(entry - stop)
    if not risk:
        return []
    sgn = 1 if str(side).upper() in ("BUY", "LONG") else -1
    return [round((t - entry) * sgn / risk, 2) for t in targets if (t - entry) * sgn > 0]


def audit(symbol: str, side: str, entry: float, stop: float, targets: List[float],
          week: Optional[Dict] = None, acct: Optional[Dict] = None) -> Dict:
    """Pure. week: range-map 'W' period {up_reach, down_reach}; acct: account.status()."""
    rs = sorted(r_multiples(side, entry, stop, targets))
    flags: List[str] = []
    if not rs:
        flags.append("no target on the right side")
    else:
        if rs[0] < MIN_TP1_R:
            flags.append(f"TP1 only {rs[0]}R")
        if rs[-1] < MIN_BEST_R:
            flags.append(f"best target only {rs[-1]}R")
    buy = str(side).upper() in ("BUY", "LONG")
    tps = sorted(targets, key=lambda t: abs(t - entry))
    if week and tps:
        lim = week.get("up_reach") if buy else week.get("down_reach")
        if lim is not None and ((buy and tps[0] > lim) or (not buy and tps[0] < lim)):
            flags.append(f"TP1 beyond the week's expected {'high' if buy else 'low'} {lim:g}")
    risk_usd = (acct or {}).get("risk_usd")
    if acct and acct.get("block"):
        flags.append(acct["block"])
    elif acct and acct.get("brake"):
        flags.append(f"drawdown brake ({acct['dd_pct']}% off peak) — half risk")
    parts = [" · ".join(f"TP{i + 1} {r}R" for i, r in enumerate(rs)) or "no targets"]
    if risk_usd:
        parts.append(f"risk ${risk_usd:,.0f}")
    line = "🧮 R:R " + " · ".join(parts) + (" — ⚠️ " + "; ".join(flags) if flags else " ✅")
    return {"r": rs, "tp1_r": rs[0] if rs else None, "flags": flags, "ok": not flags, "line": line}


async def audit_live(symbol: str, side: str, entry: float, stop: float, targets: List[float]) -> Dict:
    week = acct = None
    try:
        from services import range_map
        week = ((await range_map.for_symbol(symbol)).get("periods") or {}).get("W")
    except Exception:
        pass
    try:
        from services import account
        acct = await account.status()
    except Exception:
        pass
    return audit(symbol, side, entry, stop, targets, week, acct)


def weekly(rows: List[Dict], days: int = 28, now: Optional[float] = None) -> Dict[str, Dict]:
    """Per engine (source): resolved trades in the window → planned vs banked."""
    from services.snapshots import realised_r
    now = now or time.time()
    out: Dict[str, Dict] = {}
    for s in rows:
        if s.get("result") not in ("win", "loss", "breakeven") or (s.get("closed_at") or 0) < now - days * 86400:
            continue
        rr = realised_r(s)
        rs = r_multiples(s["side"], s["entry"], s["stop"], s.get("targets") or [])
        if rr is None or not rs:
            continue
        for src in str(s.get("source") or "?").split("+"):
            e = out.setdefault(src, {"n": 0, "tp1_hits": 0, "plan_tp1_r": 0.0, "banked_r": 0.0, "flagged": 0})
            e["n"] += 1
            e["tp1_hits"] += int(bool(s.get("hits")))
            e["plan_tp1_r"] += rs[0]
            e["banked_r"] += rr
            e["flagged"] += int(bool((s.get("audit") or {}).get("flags")))
    for e in out.values():
        n = e["n"]
        hit = e["tp1_hits"] / n
        e.update(tp1_hit_pct=round(100 * hit), plan_tp1_r=round(e["plan_tp1_r"] / n, 2),
                 banked_r=round(e["banked_r"] / n, 2),
                 leak_r=round(hit * e["plan_tp1_r"] / n - (1 - hit) - e["banked_r"] / n, 2))
    return out


def text(stats: Dict[str, Dict], open_rows: List[Dict], days: int = 28) -> str:
    lines = [f"🧮 Risk-reward audit (last {days} days, resolved trades per engine)"]
    if not stats:
        lines.append("no resolved trades in the window yet")
    for src, e in sorted(stats.items(), key=lambda kv: -kv[1]["n"]):
        lines.append(f"• {src}: {e['n']} trades · TP1 planned {e['plan_tp1_r']}R, hit {e['tp1_hit_pct']}% · "
                     f"banked {e['banked_r']:+}R/trade" + (f" · leak {e['leak_r']:+}R" if abs(e["leak_r"]) >= 0.1 else "")
                     + (f" · {e['flagged']} flagged at entry" if e["flagged"] else ""))
    if open_rows:
        lines.append("Open trades:")
        for s in open_rows[-8:]:
            a = s.get("audit") or {}
            lines.append(f"  {s['symbol']} {s['side']} @ {s['entry']:g}: " + (a.get("line") or "no audit"))
    return "\n".join(lines)
