"""Prediction-market sentiment — Kalshi + Polymarket, read for anything that moves the markets we trade.

Public data, no keys:
  • Kalshi (api.elections.kalshi.com): the Fed rate ladder for the next meetings ("upper bound above X % after
    the meeting") → hike / hold / cut odds against today's rate.
  • Polymarket (gamma-api.polymarket.com): the ~500 busiest open markets, filtered by theme — Fed path,
    recession, inflation, Bitcoin / gold / oil / S&P price targets, tariffs / shutdown risk.
Each relevant market maps its YES outcome to our assets (e.g. "Fed hikes" → USD ↑, gold ↓, S&P ↓, BTC ↓). When its
odds MOVE (≥ 5 pts in 24 h) that is a tilt; tilts are summed per asset (weighted by 24 h volume) and compared with
the system's own trend read (Elliott W1 + D1) → aligned / against.

Information only — never a vote in the council, never a trade. Big moves (≥ 10 pts, ≥ $50k volume) and Fed-odds
shifts (≥ 10 pts) are sent to the owner once. Daily snapshots are kept so the "do odds shifts lead price?" test
can be run once enough history exists (backtest first).
"""
import datetime as dt
import json
import re
import time
from typing import Dict, List, Optional

KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
POLY = "https://gamma-api.polymarket.com/markets"
KEY_STATE, KEY_HIST, KEY_SENT = "pm_state", "pm_history", "pm_sent"
MOVE_PTS, ALERT_PTS, ALERT_VOL, FED_ALERT_PTS = 0.05, 0.10, 50000.0, 0.10

# theme → (regex on the question, YES-outcome direction per asset)
THEMES = [
    ("fed_hike", r"\bfed\b.*\b(increase|hike|raise)|\brate hike", {"USD": 1, "XAU/USD": -1, "US500": -1, "BTC/USD": -1}),
    ("fed_cut", r"\bfed\b.*\b(decrease|cut|lower)|\brate cut", {"USD": -1, "XAU/USD": 1, "US500": 1, "BTC/USD": 1}),
    ("fed_hold", r"\bfed\b.*\bno change", {}),
    ("recession", r"\brecession\b", {"US500": -1, "XAU/USD": 1, "USD/JPY": -1}),
    ("inflation", r"\b(inflation|cpi)\b.*\b(above|over|higher|exceed|at least)", {"USD": 1, "XAU/USD": 1}),
    ("btc_up", r"\b(bitcoin|btc)\b.*\b(reach|above|hit|over)\b", {"BTC/USD": 1}),
    ("btc_down", r"\b(bitcoin|btc)\b.*\b(dip|below|fall|drop|under)\b", {"BTC/USD": -1}),
    ("gold_up", r"\bgold\b.*\b(reach|above|hit|over|all.time high)", {"XAU/USD": 1}),
    ("gold_down", r"\bgold\b.*\b(dip|below|fall|drop|under)\b", {"XAU/USD": -1}),
    ("oil_up", r"\b(oil|crude|wti|brent)\b.*\b(reach|above|hit|over|all.time high)", {"USOIL": 1}),
    ("oil_down", r"\b(oil|crude|wti|brent)\b.*\b(dip|below|fall|drop|under)\b", {"USOIL": -1}),
    ("stocks_up", r"\b(s&p|spx|nasdaq|dow|stock market)\b.*\b(reach|above|hit|over|record|all.time high)", {"US500": 1}),
    ("stocks_down", r"\b(s&p|spx|nasdaq|dow|stock market)\b.*\b(crash|dip|below|fall|drop|under|correction)", {"US500": -1}),
    ("risk_off", r"\b(government shutdown|us default|debt ceiling)\b", {"US500": -1, "XAU/USD": 1}),
]
USD_PAIRS = {"EUR/USD": -1, "GBP/USD": -1, "AUD/USD": -1, "NZD/USD": -1, "USD/JPY": 1, "USD/CAD": 1, "USD/CHF": 1}


def theme_of(question: str) -> Optional[tuple]:
    q = question.lower()
    for name, rx, impact in THEMES:
        if re.search(rx, q):
            return name, impact
    return None


def _f(v) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


PRICE_THEMES = {"btc_up", "btc_down", "gold_up", "gold_down", "oil_up", "oil_down", "stocks_up", "stocks_down"}
MIN_DAYS_PRICE = 7          # a price target settling within a week just echoes spot — not sentiment


def poly_rows(markets: List[Dict], today: Optional[dt.date] = None) -> List[Dict]:
    """Relevant Polymarket markets with YES probability, 24 h change and volume."""
    today = today or dt.date.today()
    out = []
    for m in markets:
        t = theme_of(m.get("question") or "")
        if not t:
            continue
        try:
            prices = json.loads(m.get("outcomePrices") or "[]")
            outcomes = json.loads(m.get("outcomes") or "[]")
        except (TypeError, ValueError):
            continue
        if not prices or (outcomes and str(outcomes[0]).lower() != "yes"):
            continue
        end = str(m.get("endDate") or "")[:10]
        if t[0] in PRICE_THEMES and end and end < (today + dt.timedelta(days=MIN_DAYS_PRICE)).isoformat():
            continue
        out.append({"src": "polymarket", "id": str(m.get("id")), "q": m["question"], "theme": t[0], "impact": t[1],
                    "p": _f(prices[0]), "d24": _f(m.get("oneDayPriceChange")) or 0.0,
                    "vol24": _f(m.get("volume24hr")) or 0.0, "end": str(m.get("endDate") or "")[:10]})
    return out


def fed_odds(ladder: List[Dict], current_upper: float) -> Optional[Dict]:
    """Kalshi 'upper bound above X %' ladder → P(hike) / P(hold) / P(cut) against today's upper bound."""
    pts = {}
    for m in ladder:
        x = _f(str(m.get("subtitle") or "").rstrip("%"))
        p = _f(m.get("last_price_dollars"))
        if x is not None and p is not None:
            pts[round(x, 2)] = p
    above_now = pts.get(round(current_upper, 2))
    above_below = pts.get(round(current_upper - 0.25, 2))
    if above_now is None or above_below is None:
        return None
    hike = above_now
    hold = max(0.0, above_below - above_now)
    cut = max(0.0, 1 - above_below)
    return {"hike": round(hike, 3), "hold": round(hold, 3), "cut": round(cut, 3), "upper_now": current_upper}


def tilts(rows: List[Dict]) -> Dict[str, Dict]:
    """Odds MOVING (≥ 5 pts in 24 h) toward an outcome tilt its assets; volume-weighted sum per asset.
    USD tilts are spread onto the USD pairs (EUR/USD ↓ when USD ↑ …)."""
    acc: Dict[str, Dict] = {}
    for r in rows:
        if abs(r["d24"]) < MOVE_PTS or not r["impact"]:
            continue
        w = max(r["vol24"], 1.0) ** 0.5 * (1 if r["d24"] > 0 else -1)
        for asset, d in r["impact"].items():
            targets = USD_PAIRS.items() if asset == "USD" else [(asset, 1)]
            for sym, k in targets:
                a = acc.setdefault(sym, {"score": 0.0, "n": 0, "drivers": []})
                a["score"] += w * d * k
                a["n"] += 1
                if len(a["drivers"]) < 3:
                    a["drivers"].append(f"{r['q'][:70]} ({r['p'] * 100:.0f}%, {r['d24'] * 100:+.0f} pts)")
    for a in acc.values():
        a["tilt"] = 1 if a["score"] > 0 else -1 if a["score"] < 0 else 0
    return acc


def align(tilt: int, bias: int) -> str:
    if not tilt or not bias:
        return "—"
    return "aligned" if tilt == bias else "against"


def text(rep: Dict) -> str:
    lines = ["🔮 *Prediction markets* (Kalshi + Polymarket · sentiment, information only)"]
    f = rep.get("fed")
    if f:
        lines.append(f"🏛 Fed next meeting (Kalshi{', closes ' + f['close'] + ' UTC' if f.get('close') else ''}): "
                     f"hike ≈{f['hike'] * 100:.0f}% · hold ≈{f['hold'] * 100:.0f}% · cut ≈{f['cut'] * 100:.0f}% "
                     f"(upper bound now {f['upper_now']:.2f} %; 1-cent ticks, so a few % is noise)"
                     + (f" · Δ hike {f['d_hike'] * 100:+.0f} pts since last read" if f.get("d_hike") is not None else ""))
    for sym, a in sorted((rep.get("tilts") or {}).items(), key=lambda kv: -abs(kv[1]["score"])):
        lines.append(f"• {sym}: odds tilting {'▲ UP' if a['tilt'] > 0 else '▼ DOWN'} · system trend "
                     f"{ {1: 'UP', -1: 'DOWN', 0: '—'}.get(a.get('bias', 0), '—') } → {a.get('align', '—')}")
        for d in a["drivers"][:2]:
            lines.append(f"   ↳ {d}")
    movers = rep.get("movers") or []
    if movers:
        lines.append("Biggest relevant moves (24 h):")
        for r in movers[:6]:
            lines.append(f"   {r['d24'] * 100:+.0f} pts → {r['p'] * 100:.0f}% · {r['q'][:80]} (${r['vol24']:,.0f} 24h)")
    if not f and not movers and not rep.get("tilts"):
        lines.append("No relevant market moved ≥ 5 pts in 24 h.")
    lines.append("Sentiment ≠ entry. Not a council vote; snapshots kept for a future lead / lag test.")
    return "\n".join(lines)


async def _get(url: str, params: Dict) -> Optional[object]:
    import httpx
    try:
        async with httpx.AsyncClient(timeout=20, headers={"User-Agent": "wildchance-research/1.0"}) as c:
            r = await c.get(url, params=params)
        return r.json() if r.status_code == 200 else None
    except Exception:
        return None


async def fetch_poly(pages: int = 5) -> List[Dict]:
    out: List[Dict] = []
    for i in range(pages):
        d = await _get(POLY, {"limit": 100, "offset": 100 * i, "active": "true", "closed": "false",
                              "order": "volume24hr", "ascending": "false"})
        if not isinstance(d, list) or not d:
            break
        out += d
    return out


def nearest_ladder(ladders: List[List[Dict]], now_iso: str) -> List[Dict]:
    """The meeting that closes soonest and has not closed — by close time, never by ticker text
    (tickers sort 27APR before 27JAN)."""
    live = [ms for ms in ladders if ms and str(ms[0].get("close_time", "")) > now_iso]
    return min(live, key=lambda ms: str(ms[0]["close_time"])) if live else []


async def fetch_kalshi_fed() -> List[Dict]:
    ev = await _get(f"{KALSHI}/events", {"series_ticker": "KXFED", "status": "open", "limit": 10})
    ladders = []
    for e in (ev or {}).get("events") or []:
        d = await _get(f"{KALSHI}/markets", {"event_ticker": e["event_ticker"], "limit": 50})
        ms = (d or {}).get("markets") or []
        for m in ms:
            m["event_ticker"] = e["event_ticker"]
        ladders.append(ms)
    return nearest_ladder(ladders, dt.datetime.now(dt.timezone.utc).isoformat())


async def run(notify: bool = False) -> Dict:
    from services import data_store, elliott, fed_policy
    poly = poly_rows(await fetch_poly())
    ladder = await fetch_kalshi_fed()
    decs = fed_policy.decisions()
    fed = fed_odds(ladder, decs[-1]["rate"]) if (ladder and decs) else None
    if fed and ladder:
        fed["event"] = ladder[0].get("event_ticker")
        fed["close"] = str(ladder[0].get("close_time", ""))[:16]
    prev, _ = await data_store.get(KEY_STATE)
    prev = dict(prev or {})
    if fed and prev.get("fed") and prev["fed"].get("event") == fed.get("event"):
        fed["d_hike"] = round(fed["hike"] - prev["fed"]["hike"], 3)
    tl = tilts(poly)
    for sym, a in tl.items():
        try:
            e = await elliott.for_symbol(sym)
            a["bias"] = e.get("bias", 0) if e.get("ok") else 0
        except Exception:
            a["bias"] = 0
        a["align"] = align(a["tilt"], a["bias"])
    movers = sorted([r for r in poly if abs(r["d24"]) >= MOVE_PTS], key=lambda r: -abs(r["d24"]) * (r["vol24"] ** 0.5))
    rep = {"t": time.time(), "fed": fed, "tilts": tl, "movers": movers[:12], "n_relevant": len(poly)}
    rep["text"] = text(rep)
    news = []
    if notify:
        sent, _ = await data_store.get(KEY_SENT)
        sent = {k: v for k, v in dict(sent or {}).items() if time.time() - v < 3 * 86400}
        day = dt.date.today().isoformat()
        for r in movers:
            k = f"{r['src']}:{r['id']}:{day}"
            if abs(r["d24"]) >= ALERT_PTS and r["vol24"] >= ALERT_VOL and k not in sent:
                sent[k] = time.time()
                imp = ", ".join(f"{s} {'↑' if d > 0 else '↓'}" for s, d in r["impact"].items()) or "no direct mapping"
                news.append(f"🔮 {r['q'][:90]} → {r['p'] * 100:.0f}% ({r['d24'] * 100:+.0f} pts 24h, ${r['vol24']:,.0f}) · "
                            f"YES means {imp}")
        if fed and fed.get("d_hike") is not None and abs(fed["d_hike"]) >= FED_ALERT_PTS:
            news.append(f"🏛 Kalshi Fed odds moved: hike {fed['hike'] * 100:.0f}% ({fed['d_hike'] * 100:+.0f} pts) for {fed['event']}")
        await data_store.put(KEY_SENT, sent)
        if news:
            from services.owner_notify import send
            await send("🔮 *Prediction markets*\n" + "\n".join(news) + "\nSentiment only — /odds for the board.")
        await data_store.put(KEY_STATE, {"fed": fed, "t": time.time(), "text": rep["text"]})   # the VIP desk reads this
        hist, _ = await data_store.get(KEY_HIST)                # one snapshot a day for the future lead/lag test
        hist = list(hist or [])
        if not hist or hist[-1].get("day") != day:
            hist.append({"day": day, "fed": fed, "tilts": {s: round(a["score"], 2) for s, a in tl.items()},
                         "top": [{k: r[k] for k in ("q", "p", "d24", "theme")} for r in movers[:10]]})
            await data_store.put(KEY_HIST, hist[-800:])
    rep["news"] = news
    return rep
