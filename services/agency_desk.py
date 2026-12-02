"""Agency desk — three AI analysts + one asset specialist (personas from .claude/agents, The Agency, MIT) that read
WildChance's OWN cached data for a market and file a structured view for the council.

  researcher  agency-investment-researcher — bear case first, variant perception
  analyst     agency-financial-analyst     — scenarios, probabilities, risk/reward
  checker     agency-reality-checker       — default NEEDS-EVIDENCE skeptic
  specialist  metals / fx / crypto / indices brief, with that asset class's extra data
              (DXY + CME for metals, Level-3 order flow for BTC, VIX for indices)

How it stays out of the trade path:
  • the model is called ONLY by the scheduled job (3×/day), never during a council check —
    the council reads the cached view (no network, no latency, nothing to fail open);
  • each seat sees only the data packet built here (thesis leg, yearly position + runner
    odds, Elliott, OU, weekly range used, macro surprise, next red-folder events, backtest
    record) and must answer strict JSON; anything else is discarded;
  • council seat "agency" starts in SHADOW (AGENCY_DESK_MODE=shadow): its vote is recorded on
    every case and graded like every agent (accuracy, mute, drift) but does NOT count toward
    GO / HOLD. The owner switches it to "live" only once /ops/agency shows it earning its seat.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import re
from typing import Dict, List, Optional

from decouple import config

KEY = "agency_desk"
MODE = str(config("AGENCY_DESK_MODE", default="shadow")).lower()          # shadow | live | off
SYMBOLS = [s.strip().upper() for s in str(config("AGENCY_DESK_SYMBOLS",
                                                 default="XAUUSD,BTCUSD,EURUSD,GBPUSD,USDJPY,XAGUSD")).split(",") if s.strip()]
MAX_AGE_H = float(config("AGENCY_DESK_MAX_AGE_H", default="10"))
MIN_CONV = float(config("AGENCY_DESK_MIN_CONVICTION", default="0.6"))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEATS = {"researcher": "agency-investment-researcher.md", "analyst": "agency-financial-analyst.md",
         "checker": "agency-reality-checker.md"}
FALLBACK = {"researcher": "You are a veteran investment researcher. Write the bear case first; agree with "
                          "consensus only when the evidence forces you to.",
            "analyst": "You are a financial analyst. Think in scenarios with probabilities and risk/reward.",
            "checker": "You are a reality checker. Default to NEUTRAL unless the evidence is overwhelming."}
SPECIALIST = {
    "metals": "You are a precious-metals desk specialist (gold, silver). You weigh the US dollar (DXY), real "
              "yields and Fed policy, central-bank and ETF flows, the gold/silver ratio, CME option levels and "
              "the yearly range ladder. Gold falls when the dollar and real yields rise; a hike cycle is a headwind.",
    "fx": "You are a G10 FX desk specialist. You weigh rate differentials and central-bank direction, macro "
          "surprises of BOTH currencies, and positioning. Desk research: breaks against a fresh Fed policy shift "
          "fail most often; calm-policy periods give the cleanest runs.",
    "crypto": "You are a crypto desk specialist (BTC). You weigh order-book flow (walls, absorption, spoofing), "
              "risk appetite, the dollar and liquidity, and the cycle position; you distrust thin weekend moves.",
    "indices": "You are an equity-index desk specialist (US indices). You weigh the VIX regime, rates and the "
               "Fed, earnings season and breadth; stress (VIX >= 25) is risk-off.",
}
RULES = ("\n\n--- WILDCHANCE DESK RULES ---\nYou are one seat on a trading council desk. Use ONLY the DATA "
         "JSON in the user message: no outside facts, no prices or news you were not given. Decide the "
         "next 1-5 trading days for the market. Reply with ONE JSON object and nothing else:\n"
         '{"bias": "BUY" | "SELL" | "NEUTRAL", "conviction": 0.0-1.0, "why": "<=25 words", '
         '"risk": "<=15 words: what proves you wrong"}')


def asset_group(symbol: str) -> str:
    s = symbol.upper().replace("/", "")
    if s.startswith(("XAU", "XAG", "GOLD", "SILVER")):
        return "metals"
    if s.startswith(("BTC", "ETH", "SOL", "XRP")):
        return "crypto"
    if s.startswith(("NAS", "SPX", "US30", "US500", "US100", "DJI", "NDX", "GER", "DE40", "UK100", "JP225")):
        return "indices"
    return "fx"


def seats_for(symbol: str) -> List[str]:
    return list(SEATS) + ["specialist"]


def persona(seat: str, symbol: str = "") -> str:
    """The agent file's body (frontmatter stripped, capped) + the desk rules; the specialist
    seat gets the asset-class brief."""
    if seat == "specialist":
        return SPECIALIST[asset_group(symbol)] + RULES
    try:
        txt = open(os.path.join(ROOT, ".claude", "agents", SEATS[seat]), encoding="utf-8").read()
        txt = re.sub(r"^---.*?---\s*", "", txt, count=1, flags=re.S)[:3000]
    except OSError:
        txt = FALLBACK[seat]
    return txt + RULES


def parse(text: Optional[str]) -> Optional[Dict]:
    """Strict: a JSON object with a valid bias and a 0-1 conviction, else None."""
    if not text:
        return None
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
        bias = str(d.get("bias", "")).upper()
        conv = float(d.get("conviction"))
    except (ValueError, TypeError):
        return None
    if bias not in ("BUY", "SELL", "NEUTRAL") or not 0 <= conv <= 1:
        return None
    return {"bias": bias, "conviction": round(conv, 2), "why": str(d.get("why", ""))[:200],
            "risk": str(d.get("risk", ""))[:120]}


def consensus(seats: Dict[str, Optional[Dict]], min_conv: float = MIN_CONV) -> Dict:
    """BUY/SELL only when ≥ 2 seats call it with conviction ≥ min_conv and none calls the other way."""
    calls = {k: v["bias"] for k, v in seats.items() if v and v["bias"] != "NEUTRAL" and v["conviction"] >= min_conv}
    buys, sells = sum(1 for b in calls.values() if b == "BUY"), sum(1 for b in calls.values() if b == "SELL")
    bias = "BUY" if buys >= 2 and not sells else "SELL" if sells >= 2 and not buys else "NEUTRAL"
    return {"bias": bias, "buys": buys, "sells": sells, "filed": sum(1 for v in seats.values() if v)}


async def packet(symbol: str) -> Dict:
    """WildChance's cached reads for one market — the only thing the desk sees."""
    sym = symbol.upper().replace("/", "")
    out: Dict = {"symbol": sym, "asof_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M")}
    try:
        from services import thesis
        r = await thesis.run(sym)
        if r.get("ok"):
            out["price"] = r["price"]
            out["owner_thesis"] = {"title": r.get("title"), "leg": r["leg"]["text"], "medium_bias": r["medium_bias"],
                                   "scenarios": [{"name": s["name"], "side": s["side"], "state": s["state"],
                                                  "next_target": s.get("next_target")} for s in r["scenarios"]]}
    except Exception:
        pass
    try:
        from services import yearly_cbdr as yc
        y = await yc.run(sym)
        if y.get("ok"):
            out.setdefault("price", y.get("price"))
            last = (y.get("years") or [None])[-1]
            out["yearly"] = {"control_year": y.get("control"), "position_box_units": last and last.get("position"),
                             "box": last and [last.get("box_low"), last.get("box_high")],
                             "runner_odds": [yc.runner_line(sym, z["year"], z.get("peak") or {})
                                             for z in (y.get("years") or [])[-2:]]}
    except Exception:
        pass
    try:
        from services import elliott
        w = await elliott.for_symbol(sym)
        if w.get("ok"):
            out["elliott"] = {"W1": w["W1"]["label"], "D1": w["D1"]["label"], "bias": w["bias"], "aligned": w["aligned"]}
    except Exception:
        pass
    try:
        from services import ou
        f = await ou.for_symbol(sym)
        if f:
            out["ou"] = {"state": f.get("state"), "half_life_days": f.get("half_life"), "z": f.get("z")}
    except Exception:
        pass
    try:
        from services import range_map
        rm = await range_map.for_symbol(sym)
        wk = (rm.get("periods") or {}).get("W")
        if wk:
            out["week"] = {"used_pct": wk.get("used_pct"), "profile": (rm.get("profile") or {}).get("name")}
    except Exception:
        pass
    try:
        from services import macro_surprise as ms
        st = await ms.load()
        ccys = [c for c in (sym[:3], sym[3:6]) if c in ms.CCYS]
        out["macro_surprise_90d"] = {c: ms.surprise_index(st, c) for c in ccys}
    except Exception:
        pass
    try:
        from services import econ_calendar as ec
        now = dt.datetime.now(dt.timezone.utc)
        ccys = {sym[:3], sym[3:6], "USD"}
        nxt = [e for e in ec._events if str(e.get("impact", "")).lower() == "high" and e.get("ccy") in ccys
               and str(e.get("time_utc", "")) >= now.strftime("%Y-%m-%dT%H:%M")]
        out["next_red_events"] = [f"{e.get('time_utc')} {e.get('ccy')} {e.get('title')}" for e in nxt[:5]]
    except Exception:
        pass
    grp = asset_group(sym)
    out["asset_class"] = grp
    try:                                                  # specialist extras
        if grp == "metals":
            from services import thesis
            d = await thesis.run("DXY")
            if d.get("ok"):
                out["dxy"] = {"price": d["price"], "leg": d["leg"]["text"]}
            from services import data_store
            g, _ = await data_store.get("cme_gold_chain")
            if g and g.get("asof"):
                out["cme_bulletin_asof"] = g["asof"]
        elif grp == "crypto":
            from services import orderflow_l3
            of = orderflow_l3.status()
            if not of.get("stale") and of.get("price") is not None:
                out["orderflow_l3"] = {k: of.get(k) for k in ("score", "aggression", "depth_imbalance", "absorption",
                                                              "spoof_bids_btc", "spoof_asks_btc")}
        elif grp == "indices":
            from services.data_feeds import macro_cached
            out["vix"] = macro_cached().get("vix")
    except Exception:
        pass
    try:                                                  # level radar: what is fresh vs already mitigated
        from services import level_radar
        m = ((await level_radar.summary()).get("markets") or {})
        r = next((v for k, v in m.items() if k.replace("/", "") == sym), None)
        if r and not r.get("error"):
            out["level_radar"] = {k: r.get(k) for k in ("fresh", "tapped", "broken", "fresh_above", "fresh_below")}
    except Exception:
        pass
    try:
        from services import backtest
        z = await backtest.edge("z", sym)
        if z and z.get("trades"):
            out["z_engine_backtest"] = {"trades": z["trades"], "expectancy_r": z.get("expectancy_r")}
    except Exception:
        pass
    return out


async def ask_seat(seat: str, data: Dict) -> Optional[Dict]:
    from services import ai_sentiment as ai
    msgs = [{"role": "system", "content": persona(seat, data.get("symbol", ""))},
            {"role": "user", "content": "DATA = " + json.dumps(data, default=str)[:6000]}]
    return parse(await ai.ask_model(msgs, role="fast"))


async def run(symbols: Optional[List[str]] = None, notify: bool = False) -> Dict:
    """Scheduled: file a fresh view per market (3 seats). Keeps the previous view on failure."""
    from services import data_store
    store, _ = await data_store.get(KEY)
    store = dict(store or {})
    done = {}
    for sym in symbols or SYMBOLS:
        data = await packet(sym)
        names = list(seats_for(sym))                        # the seats answer side by side, not in turn
        answers = await asyncio.gather(*[ask_seat(s, data) for s in names], return_exceptions=True)
        seats = {s: (a if not isinstance(a, Exception) else None) for s, a in zip(names, answers)}
        if not any(seats.values()):
            done[sym] = {"ok": False, "reason": "no seat answered (AI down?) — previous view kept"}
            continue
        view = {"t": dt.datetime.now(dt.timezone.utc).isoformat(), "seats": seats,
                "consensus": consensus(seats), "price": data.get("price")}
        store[sym] = view
        done[sym] = {"ok": True, **view["consensus"]}
    await data_store.put(KEY, store)
    if notify:
        from services.owner_notify import send
        await send(text(store, MODE))
    return {"mode": MODE, "markets": done}


def fresh(view: Optional[Dict], now: Optional[dt.datetime] = None, max_age_h: float = MAX_AGE_H) -> bool:
    if not view or not view.get("t"):
        return False
    now = now or dt.datetime.now(dt.timezone.utc)
    return (now - dt.datetime.fromisoformat(view["t"])).total_seconds() <= max_age_h * 3600


_cache: Dict = {"t": 0.0, "v": {}}


async def cached(symbol: str) -> Optional[Dict]:
    """The council's read: the stored view (memory-cached 5 min) — never calls the model."""
    import time
    if time.time() - _cache["t"] > 300:
        try:
            from services import data_store
            v, _ = await data_store.get(KEY)
            _cache.update(t=time.time(), v=dict(v or {}))
        except Exception:
            _cache.update(t=time.time(), v={})
    return _cache["v"].get(symbol.upper().replace("/", ""))


def text(store: Dict, mode: str = MODE) -> str:
    lines = [f"🧑‍💼 Agency desk ({mode}) — AI analysts on WildChance data"]
    for sym, v in sorted(store.items()):
        c = v.get("consensus") or {}
        seats = " · ".join(f"{k} {s['bias'][0]}{s['conviction']:.1f}" if s else f"{k} —"
                           for k, s in (v.get("seats") or {}).items())
        lines.append(f"• {sym}: *{c.get('bias', '?')}* ({seats})")
        r = (v.get("seats") or {}).get("researcher")
        if r and r.get("risk"):
            lines.append(f"   risk: {r['risk']}")
    lines.append("Shadow = graded on every case, not counted in GO/HOLD." if mode == "shadow" else
                 "Live = counts as one council agent (graded and muted like the rest).")
    return "\n".join(lines)
