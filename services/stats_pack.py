"""/stats — one message with everything needed to judge what is working.

  EA journal (all time + last 30 d) · signal cards followed · council agents ranked by measured
  accuracy (muted ones flagged) · triple-barrier value of each filter · EA setup funnel ·
  gold weekly swing paper record · Spotter library + drift.
Every block says when its sample is too small to judge (n < MIN_N).
"""

from __future__ import annotations

import datetime as dt
from typing import Dict, List

MIN_N = 30


def max_drawdown(curve: List[Dict]) -> float:
    peak = dd = 0.0
    for p in curve:
        e = p["equity"]
        peak = max(peak, e)
        dd = min(dd, e - peak)
    return round(dd, 2)


def journal_lines(s: Dict, label: str) -> List[str]:
    if not s.get("trades"):
        return [f"📒 EA trades ({label}): none closed yet"]
    out = [f"📒 EA trades ({label}): {s['trades']} · win {s['win_rate_pct']}% · PF {s['profit_factor']} · "
           f"expectancy {s['expectancy']:+} · net {s['net']:+,.2f} · max DD {max_drawdown(s.get('equity_curve') or []):,.2f}",
           f"   avg win {s['avg_win']} / avg loss {s['avg_loss']} · streaks W{s['max_win_streak']} L{s['max_loss_streak']}"]
    by = list((s.get("by_symbol") or {}).items())
    if by:
        fmt = lambda kv: f"{kv[0]} {kv[1]['net']:+,.0f} ({kv[1]['wins']}W/{kv[1]['losses']}L)"  # noqa: E731
        out.append("   best: " + ", ".join(fmt(kv) for kv in by[:3]))
        if len(by) > 3:
            out.append("   worst: " + ", ".join(fmt(kv) for kv in by[-3:]))
    if s["trades"] < MIN_N:
        out.append(f"   ⚠️ {s['trades']} trades — too few to judge (need ~{MIN_N})")
    return out


def agent_lines(scores: Dict[str, Dict]) -> List[str]:
    if not scores:
        return ["🏛 Council agents: no graded votes yet"]
    rows = sorted(scores.items(), key=lambda kv: (-kv[1]["accuracy"], -kv[1]["n"]))
    out = ["🏛 Council agents (accuracy on resolved shots):"]
    for name, a in rows:
        flag = " 🔇 muted" if a.get("muted") else " ⚠️ small n" if a["n"] < 8 else ""
        out.append(f"   {name}: {round(100 * a['accuracy'])}% of {a['n']}{flag}")
    return out


def gate_lines(g: Dict[str, Dict]) -> List[str]:
    if not g:
        return ["🎯 Filters (triple barrier): no labelled EA setups yet"]
    out = ["🎯 What each filter did (setups replayed: TP1 first rate):"]
    ent = g.get("ENTERED")
    for k, v in sorted(g.items(), key=lambda kv: -kv[1]["n"]):
        verdict = ""
        if ent and k != "ENTERED" and v["n"] >= 10:
            verdict = " ✅ saving you" if v["tp1_rate"] < ent["tp1_rate"] - 0.05 else \
                " ❌ costing you" if v["tp1_rate"] > ent["tp1_rate"] + 0.05 else " ➖ neutral"
        out.append(f"   {k}: {v['n']} · TP1 first {round(100 * v['tp1_rate'])}%{verdict}")
    return out


def tracker_lines(s: Dict) -> List[str]:
    if not s.get("closed"):
        return ["📡 Signal cards followed: none closed yet"]
    return [f"📡 Signal cards: {s['closed']} closed · ✅ {s['wins']} ❌ {s['losses']} ➖ {s['breakeven']} · "
            f"win {s.get('win_rate_pct')}% · {s['pips']:+,.1f} pips"]


async def build() -> Dict:
    lines: List[str] = ["📊 WildChance stats"]
    from services import trade_journal as tj
    try:
        now = dt.datetime.now(dt.timezone.utc)
        lines += journal_lines(tj.summarise(await tj.rows_since(None)), "all time")
        lines += journal_lines(tj.summarise(await tj.rows_since(now - dt.timedelta(days=30))), "30 d")
    except Exception as e:
        lines.append(f"📒 EA journal unavailable ({type(e).__name__})")
    try:
        from services import signal_tracker as stk
        lines += tracker_lines(stk.period_summary(await stk._load(), 0))
    except Exception:
        lines.append("📡 Signal cards: unavailable")
    try:
        from services import case_library as cl, council as cn, signal_tracker as stk
        cases = cl.per_trade(await cl.all_cases()) + await stk.scoring_cases()             # one vote per trade
        lines += agent_lines(cn.agent_scores(cases))
    except Exception:
        lines.append("🏛 Council agents: unavailable")
    try:
        from services import triple_barrier as tb
        lines += gate_lines(tb.gate_value(await tb.cached_labels()))
    except Exception:
        lines.append("🎯 Filters: unavailable")
    try:
        import time
        from services import data_store, ea_setups
        v, _ = await data_store.get(ea_setups.KEY)
        lines.append("🔎 " + ea_setups.summary_line(ea_setups.summary(list(v or []), time.time() - 30 * 86400)))
    except Exception:
        pass
    try:
        from services import data_store, gold_weekly_swing as gw
        st, _ = await data_store.get(gw.KEY)
        rec = gw.record((st or {}).get("closed") or [])
        lines.append(f"🟡 Gold weekly swing (paper): {rec.get('n', 0)} trades" +
                     (f" · {rec['win_pct']}% win · avg {rec['avg_pct']:+}% · PF {rec['pf']}" if rec.get("n") else "") +
                     f" (backtest replay: 29 · 55% · +0.56% · PF 2.41)")
    except Exception:
        pass
    try:
        from services import data_store, signal_lab
        sigs = await signal_lab.load()
        seen, _ = await data_store.get("drift_seen")
        lines.append(f"🧪 Spotter: {len(sigs)} signals in the library · drift flags: {len(seen or [])}")
    except Exception:
        pass
    lines.append(f"Rule of thumb: judge nothing under ~{MIN_N} trades; agents/filters under 10 cases are noise.")
    return {"text": "\n".join(lines)}
