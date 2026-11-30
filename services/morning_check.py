"""Routine morning checklist — one owner message before the London open, every weekday.

Each line is a check with ✅ / ⚠️ / ❌ and, when not green, what to do. Every check is
independent: one failing check never stops the others.

  system      server + database
  EA link     age of the newest broker bar (the EA pushes bars while MT5 runs)
  prices      TwelveData credits left today
  AI          one tiny NVIDIA call
  errors      yesterday's problem events
  CME         age of the dealer-level bulletin (gold + FX)
  spotter     proven signals in the lab library
  theses      the owner's theses vs live price (best bias per market)
  waves       Elliott markets where W1 and D1 agree
"""

from __future__ import annotations

import datetime as dt
from typing import Dict, List, Optional, Tuple

OK, WARN, BAD = "✅", "⚠️", "❌"
Check = Tuple[str, str, str]                   # (icon, name, detail)


async def _system() -> Check:
    try:
        from sqlalchemy import text
        from database.db import engine
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        backend = engine.url.get_backend_name()
        if backend.startswith("sqlite"):
            return WARN, "System", "running on local SQLite — data is wiped on redeploy (set DATABASE_URL)"
        return OK, "System", f"server up · {backend} database reachable"
    except Exception as e:
        return BAD, "System", f"database unreachable ({type(e).__name__}) — check DATABASE_URL / Neon"


async def _ea(now: dt.datetime) -> Check:
    try:
        from services.freshness import gold_status
        g = await gold_status()
        srcs = g.get("sources") or {}
        ages = [v for k, v in srcs.items() if k.startswith("broker") and v is not None]
        if not ages:
            return WARN, "EA link", "no broker bars yet — attach the EA (owner key in wildchance_token.txt)"
        age = min(ages)
        weekend = now.weekday() >= 5 or (now.weekday() == 0 and now.hour < 1)
        if age <= 30:
            return OK, "EA link", f"MT5 bars live ({age:.0f} min old)"
        if weekend:
            return OK, "EA link", f"markets closed — last bar {age / 60:.0f} h ago"
        rej = _rejected()
        if rej:
            return BAD, "EA link", (f"MT5 IS reaching the server but {rej} — put the owner sync key in "
                                    f"MQL5/Files/wildchance_token.txt (or InpBridgeToken). Without it bars + account "
                                    f"are refused and every scan falls back to TwelveData")
        return BAD, "EA link", f"last MT5 bar {age:.0f} min ago — is MT5 open, Algo Trading on, PC awake?"
    except Exception as e:
        return WARN, "EA link", f"could not read broker bars ({type(e).__name__})"


def _rejected() -> Optional[str]:
    """EA pushes the bridge refused since the server started (no / wrong owner sync key)."""
    try:
        from routes.bridge import REJECTED
    except Exception:
        return None
    if not REJECTED.get("n"):
        return None
    miss = REJECTED.get("missing") or 0
    return (f"{REJECTED['n']} pushes were refused since {str(REJECTED.get('last'))[:16]} UTC "
            + ("(no sync key sent)" if miss == REJECTED["n"] else "(wrong sync key)" if not miss else f"({miss} without a key)"))


def _td() -> Check:
    try:
        from services import td_limiter
        s = td_limiter.status()
        left = (s.get("daily_limit") or 0) - (s.get("used_today") or 0)
        if s.get("exhausted_until_utc"):
            why = " — the EA's broker bars are missing, so scans fell back to TwelveData" if _rejected() else ""
            return WARN, "Prices", f"TwelveData credits used up until {s['exhausted_until_utc']} — free pool covers{why}"
        return OK, "Prices", f"TwelveData {left} credits left today"
    except Exception:
        return WARN, "Prices", "TwelveData status unknown"


async def _ai() -> Check:
    try:
        from services import ai_sentiment as ai
        if not ai.NVIDIA_API_KEY:
            return BAD, "AI", "NVIDIA_API_KEY missing in Render"
        ai._down_until["t"] = 0.0
        txt = await ai.ask_model([{"role": "user", "content": "Reply with the single word: ok"}])
        if txt and ai.LAST_ROUTE.get("route") == "fallback":
            return WARN, "AI", f"NVIDIA down — backup route answering ({ai.LAST_FALLBACK.get('model')}) · /lab ai"
        if txt:
            return OK, "AI", f"NVIDIA answering ({ai.LAST.get('model')})"
        return BAD, "AI", f"NVIDIA failed: {str(ai.LAST.get('error') or ai.LAST.get('status'))[:90]} — /lab ai"
    except Exception as e:
        return WARN, "AI", f"check failed ({type(e).__name__})"


async def _errors() -> Check:
    try:
        from services import errors
        day = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1)).strftime("%Y-%m-%d")
        counts = await errors.load_day(day)
        total = sum(counts.values())
        top = ", ".join(f"{k} ×{v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])[:3])
        if total == 0:
            return OK, "Errors", "no problem events yesterday"
        return (WARN if total < 20 else BAD), "Errors", f"{total} yesterday ({top}) — details /health"
    except Exception:
        return WARN, "Errors", "error log unavailable"


async def _cme(today: dt.date) -> Check:
    try:
        from services import cme_bulletin as cb, data_store
        ages = {}
        g, _ = await data_store.get("cme_gold_chain")
        if g and g.get("asof"):
            ages["gold"] = (today - dt.date.fromisoformat(g["asof"])).days
        for p in ("EURUSD", "GBPUSD", "USDJPY"):
            c = await cb.cached_fx_chain(p, max_age_days=60)
            if c and c.get("asof"):
                ages[p] = (today - dt.date.fromisoformat(c["asof"])).days
        if not ages:
            return WARN, "CME levels", "no bulletin loaded — send the PDFs to the bot or upload to data/cme"
        worst = max(ages.values())
        biz = sum(1 for i in range(1, worst + 1) if (today - dt.timedelta(days=i)).weekday() < 5)
        if biz <= 2:
            return OK, "CME levels", f"bulletin fresh ({worst} day(s) old)"
        return WARN, "CME levels", f"bulletin {worst} days old — upload the latest sections (27-30, 33-40, 47, 48, 60, 62, 64)"
    except Exception as e:
        return WARN, "CME levels", f"could not read ({type(e).__name__})"


async def _spotter() -> Check:
    try:
        from services import signal_lab
        n = len(await signal_lab.load())
        if n == 0:
            return WARN, "Spotter", "no proven signals — /lab run mean reversion"
        distinct = max((v.get("signals", 0) for v in (await signal_lab.tilts()).values()), default=n)
        return OK, "Spotter", f"{distinct} distinct signals voting ({n} in the library)"
    except Exception:
        return WARN, "Spotter", "library unavailable"


async def _drift() -> Check:
    try:
        from services import data_store
        v, _ = await data_store.get("drift_seen")
        n = len(v or [])
        return (OK, "Drift", "every agent and signal holding up") if not n else \
            (WARN, "Drift", f"{n} agent/signal(s) stopped working — /drift")
    except Exception:
        return WARN, "Drift", "drift watch unavailable"


async def _labels() -> Check:
    try:
        from services import triple_barrier as tb
        g = tb.gate_value(await tb.cached_labels())
        n = sum(v["n"] for v in g.values())
        if not n:
            return OK, "Labels", "no EA setups labelled yet (needs the owner sync key + 48 h)"
        e = g.get("ENTERED")
        tail = f" · entered TP1-first {round(100 * e['tp1_rate'])}%" if e else ""
        return OK, "Labels", f"{n} setups labelled{tail} — /labels"
    except Exception:
        return WARN, "Labels", "labels unavailable"


async def _theses() -> List[str]:
    out = []
    try:
        from services import thesis
        for sym in sorted(thesis.load()):
            r = await thesis.run(sym)
            if r.get("ok"):
                b = r["best"]
                out.append(f"   {sym} {r['price']:,.2f}: {b['bias']} ({b['conviction']}) · {r['leg']['leg']}"
                           f" · medium {r['medium_bias']}")
                for g in r.get("gates") or []:
                    out.append(f"      🚦 {g['text']}")
                for sc in r.get("scenarios") or []:
                    if sc.get("gate_ok") is not None:
                        out.append(f"      {'✅' if sc['gate_ok'] else '⏳'} {sc['key']} ({sc['side']}): gates "
                                   + ("confirmed" if sc["gate_ok"] else "not confirmed yet"))
    except Exception:
        pass
    return out


async def _waves() -> List[str]:
    try:
        import asyncio
        from services import elliott, signal_lab
        res = await asyncio.gather(*(elliott.for_symbol(s) for s in signal_lab.UNIVERSE), return_exceptions=True)
        al = [r for r in res if isinstance(r, dict) and r.get("ok") and r.get("aligned")]
        return [f"   {'🟢' if r['bias'] > 0 else '🔴'} {r['symbol']}: {r['W1']['label']}" for r in al]
    except Exception:
        return []


async def run(now: Optional[dt.datetime] = None) -> Dict:
    now = now or dt.datetime.now(dt.timezone.utc)
    checks: List[Check] = [await _system(), await _ea(now), _td(), await _ai(), await _errors(),
                           await _cme(now.date()), await _spotter(), await _drift(), await _labels()]
    theses, waves = await _theses(), await _waves()
    try:
        from services import data_store, paper_strats
        pst, _ = await data_store.get(paper_strats.KEY)
        for line in paper_strats.text(dict(pst or {})).splitlines()[1:]:
            theses.append("   🧪" + line[1:])
    except Exception:
        pass
    try:
        from services import data_store, gold_weekly_swing as gw
        st, _ = await data_store.get(gw.KEY)
        st = dict(st or gw.new_state())
        rec, p = gw.record(st.get("closed") or []), st.get("pos")
        theses.append(f"   🟡 Gold weekly swing: " + (f"{'LONG' if p['side'] > 0 else 'SHORT'} open @ {p['entry']:,.2f}"
                                                     if p else "flat") + f" · paper record {rec.get('n', 0)} trades"
                      + (f", {rec['win_pct']}% win, avg {rec['avg_pct']:+}%" if rec.get("n") else ""))
    except Exception:
        pass
    try:                                                  # range map for the thesis markets
        from services import range_map, thesis
        for sym in sorted(thesis.load()):
            rm = await range_map.for_symbol(sym)
            w = (rm.get("periods") or {}).get("W")
            if w:
                theses.append(f"   📏 {sym} week {w['used_pct']}% used · ↑{range_map.fmt(w['up_reach'])} "
                              f"↓{range_map.fmt(w['down_reach'])} · {rm['profile']['name']}")
            asia = await range_map.asia_for(sym)
            if asia:
                theses.append(f"   🌏 {sym} Asia {asia['bucket']} day: ±1 SD {asia['odds'][1]}% · ±2 SD {asia['odds'][2]}% · "
                              f"±3 SD {asia['odds'][3]}%")
    except Exception:
        pass
    return {"checks": checks, "theses": theses, "waves": waves,
            "green": all(c[0] == OK for c in checks), "text": text(checks, theses, waves, now)}


def text(checks: List[Check], theses: List[str], waves: List[str], now: dt.datetime) -> str:
    bad = sum(1 for c in checks if c[0] != OK)
    head = "🟢 All systems go" if not bad else f"🟠 {bad} item(s) need attention"
    lines = [f"☀️ Morning checklist · {now:%a %d %b} · {head}"]
    lines += [f"{i} {n}: {d}" for i, n, d in checks]
    if theses:
        lines += ["🧭 Theses (best bias now):"] + theses
    if waves:
        lines += ["🌊 Elliott — W1 and D1 aligned:"] + waves
    lines.append("Bias ≠ entry — trades still need a trigger + council GO.")
    return "\n".join(lines)
