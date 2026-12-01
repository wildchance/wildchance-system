"""COT watch — the one COT idea worth tracking (docs/research/COT_EXTREMES_CBDR.md).

Rule (shadow, never in the trade path): speculators enter a 3-year COT extreme (index ≤ 10 or ≥ 90)
AND price sits outside the yearly CBDR (Q1 body) box on the contrarian side → fade the crowd for
8 weeks. Backtest 2006–2026: 219 trades, 59 % hit, edge 2.7× COT alone, positive in- and out-of-sample,
but t 1.95 — short of proof. So: record every new event, grade it at 8 weeks, review at ~60 events.

Markets: the 10 COT contracts we have history for. Weekly COT from the CFTC public API (free, no key),
falling back to the owner's history file. Daily prices: EA bars, then the free pool.
"""
import datetime as dt
import time
from typing import Dict, List, Optional

from services.cot_history import cot_index

CFTC_URL = "https://publicreporting.cftc.gov/resource/6dca-aqww.json"
KEY_STATE, KEY_BOOK = "cot_watch_state", "cot_watch_book"
HOLD_DAYS = 56
# The owner's focus set, named 2 Dec 2026 BEFORE any forward data: the 5 markets with the best 20-year
# result. Picked in-sample, so only their FORWARD record (vs the other 5) can confirm them.
FOCUS = ("JPY", "CL", "CAD", "NZD", "XAG")
TH = 10
# market → CFTC legacy code, tradable symbol, inverted (futures quote the foreign currency in USD)
MARKETS = {"EUR": ("099741", "EUR/USD", False), "GBP": ("096742", "GBP/USD", False),
           "JPY": ("097741", "USD/JPY", True), "CHF": ("092741", "USD/CHF", True),
           "CAD": ("090741", "USD/CAD", True), "AUD": ("232741", "AUD/USD", False),
           "NZD": ("112741", "NZD/USD", False), "XAU": ("088691", "XAU/USD", False),
           "XAG": ("084691", "XAG/USD", False), "CL": ("067651", "USOIL", False)}
# what the 20-year backtest said per market for this exact rule (8-week edge, z units)
HISTORY = {"JPY": "strongest (+0.41)", "CL": "+0.37, few trades", "CAD": "+0.22", "NZD": "+0.13", "XAG": "+0.13",
           "AUD": "+0.08", "CHF": "≈ 0", "GBP": "≈ 0", "XAU": "−0.10", "EUR": "LOSES (−0.23) — euro crowds trend"}


def cftc_rows(raw: List[Dict]) -> List[Dict]:
    out = []
    for r in raw:
        try:
            out.append({"date": r["report_date_as_yyyy_mm_dd"][:10], "nc_long": int(float(r["noncomm_positions_long_all"])),
                        "nc_short": int(float(r["noncomm_positions_short_all"]))})
        except (KeyError, ValueError, TypeError):
            continue
    return sorted(out, key=lambda x: x["date"])


async def history(market: str) -> List[Dict]:
    """~3.5 years of weekly COT from the CFTC; the owner's file if the API is unreachable."""
    code = MARKETS[market][0]
    try:
        import httpx
        async with httpx.AsyncClient(timeout=20) as c:
            raw = (await c.get(CFTC_URL, params={"cftc_contract_market_code": code, "$limit": 200,
                                                 "$order": "report_date_as_yyyy_mm_dd DESC"})).json()
        rows = cftc_rows(raw if isinstance(raw, list) else [])
        if len(rows) >= 60:
            return rows
    except Exception:
        pass
    from services import cot_history
    return [{"date": r["date"], "nc_long": r.get("nc_long"), "nc_short": r.get("nc_short")}
            for r in cot_history.load().get(market, [])][-200:]


def q1_box(bars: List[tuple], year: int) -> Optional[Dict]:
    q1 = [b for b in bars if b[0].year == year and b[0].month <= 3]
    if len(q1) < 40:
        return None
    lo, hi = min(min(b[1], b[4]) for b in q1), max(max(b[1], b[4]) for b in q1)
    return {"year": year, "low": lo, "high": hi} if hi > lo else None


def box_position(bars: List[tuple], on: dt.date) -> Optional[Dict]:
    """Where the last close sits in the yearly box (0 = box low, 1 = box high). The year's box
    exists only once Q1 has closed; before April the previous year's box is used."""
    if not bars:
        return None
    yr = on.year if on.month > 3 else on.year - 1
    b = q1_box(bars, yr)
    if not b:
        return None
    px = bars[-1][4]
    return {"year": yr, "pos": round((px - b["low"]) / (b["high"] - b["low"]), 2), "price": px,
            "low": b["low"], "high": b["high"]}


def assess(market: str, rows: List[Dict], bars: List[tuple], today: dt.date) -> Dict:
    """One market's state: COT index, extreme, first week, fade side, box position, combo."""
    _, symbol, inv = MARKETS[market]
    idx, prev = cot_index(rows, "nc"), cot_index(rows, "nc", at=-2) if len(rows) > 1 else None
    fut = [(d, 1 / o, 1 / l, 1 / h, 1 / c) for d, o, h, l, c in bars] if inv else bars   # futures terms
    bp = box_position(fut, today)
    side = 0
    if idx is not None:
        side = -1 if idx >= 100 - TH else 1 if idx <= TH else 0          # contrarian, in futures terms
    # first week into THIS extreme (as in the backtest: a flip from one extreme to the other counts)
    first = bool(prev is not None and ((side < 0 and prev < 100 - TH) or (side > 0 and prev > TH)))
    outside = bool(side and bp and ((side > 0 and bp["pos"] <= 0) or (side < 0 and bp["pos"] >= 1)))
    trade_side = None
    if side:
        trade_side = ("BUY" if side > 0 else "SELL") if not inv else ("SELL" if side > 0 else "BUY")
    return {"market": market, "symbol": symbol, "report": rows[-1]["date"] if rows else None,
            "index": idx, "prev_index": prev, "extreme": bool(side), "first_week": first,
            "crowd": "short" if side > 0 else "long" if side < 0 else None,
            "trade": f"{trade_side} {symbol}" if trade_side else None, "trade_side": trade_side,
            "box": bp, "box_pair": box_position(bars, today) if inv else bp, "combo": outside, "event": bool(first and outside), "history": HISTORY.get(market)}


def grade(entry: Dict, price: float) -> Dict:
    sgn = 1 if entry["side"] == "BUY" else -1
    return {**entry, "status": "closed", "exit": price, "ret_pct": round(100 * sgn * (price / entry["entry"] - 1), 2)}


async def _bars(symbol: str) -> List[tuple]:
    from services import broker_feed
    from services.price_pool import alt_values
    for f in (broker_feed.td_values, alt_values):
        try:
            d = await f(symbol, "1day", 400)
        except Exception:
            d = None
        vals = sorted((d or {}).get("values") or [], key=lambda v: str(v["datetime"]))
        if len(vals) > 120:
            return [(dt.date.fromisoformat(str(v["datetime"])[:10]), float(v["open"]), float(v["high"]),
                     float(v["low"]), float(v["close"])) for v in vals]
    return []


def summary(book: List[Dict], focus: Optional[bool] = None) -> Dict:
    if focus is not None:
        book = [b for b in book if (b.get("market") in FOCUS) == focus]
    closed = [b for b in book if b.get("status") == "closed"]
    rets = [b["ret_pct"] for b in closed]
    return {"events": len(book), "open": sum(b.get("status") == "open" for b in book), "closed": len(closed),
            "hit_pct": round(100 * sum(r > 0 for r in rets) / len(rets)) if rets else None,
            "avg_ret_pct": round(sum(rets) / len(rets), 2) if rets else None, "review_at": 60}


def text(state: Dict, book: List[Dict]) -> str:
    s = summary(book)
    lines = [f"📊 *COT watch* — fade the crowd at a 3-yr extreme + outside the yearly box, 8 weeks (shadow)",
             f"Record: {s['events']} events · {s['open']} open · {s['closed']} closed"
             + (f" · hit {s['hit_pct']}% · avg {s['avg_ret_pct']:+}%" if s["closed"] else "") + f" · review at {s['review_at']}"]
    for label, f in (("Focus 5 (JPY CL CAD NZD XAG)", True), ("Other 5", False)):
        fs = summary(book, f)
        lines.append(f"  {label}: {fs['events']} events · {fs['closed']} graded"
                     + (f" · hit {fs['hit_pct']}% · avg {fs['avg_ret_pct']:+}%" if fs["closed"] else ""))
    for m in state.get("markets", []):
        idx = "—" if m["index"] is None else f"{m['index']:.0f}"
        bpp = m.get("box_pair") or m["box"]
        pos = "—" if not bpp else f"{bpp['pos']:+.2f}"
        tag = "🎯 NEW EVENT" if m["event"] else "✅ combo" if m["combo"] else "extreme" if m["extreme"] else ""
        lines.append(f"• {m['market']} idx {idx} · box {pos}" + (f" · crowd {m['crowd']} → {m['trade']}" if m["trade"] else "")
                     + (f" · {tag}" if tag else "") + f" · hist {m['history']}")
    opens = [b for b in book if b.get("status") == "open"]
    for b in opens:
        lines.append(f"⏳ {b['side']} {b['symbol']} @ {b['entry']:g} since {b['entry_date']} · grade {b['exit_due']}")
    lines.append("Context only — not a signal. Combo = crowd extreme AND price outside the yearly box.")
    return "\n".join(lines)


async def run(notify: bool = False, today: Optional[dt.date] = None) -> Dict:
    from services import data_store
    today = today or dt.date.today()
    book, _ = await data_store.get(KEY_BOOK)
    book = list(book or [])
    markets, news = [], []
    for m, (_, symbol, _) in MARKETS.items():
        rows = await history(m)
        bars = await _bars(symbol)
        st = assess(m, rows, bars, today)
        markets.append(st)
        key = f"{m}:{st['report']}"
        if st["event"] and bars and not any(b["key"] == key for b in book):
            book.append({"key": key, "market": m, "symbol": symbol, "side": st["trade_side"], "report": st["report"],
                         "entry_date": today.isoformat(), "entry": bars[-1][4], "index": st["index"],
                         "box_pos": st["box"]["pos"], "status": "open",
                         "exit_due": (today + dt.timedelta(days=HOLD_DAYS)).isoformat()})
            news.append(f"🎯 New COT event: {st['trade']} @ {bars[-1][4]:g} — crowd {st['crowd']} (index "
                        f"{st['index']:.0f}), box {st['box']['pos']:+.2f}. Shadow, graded {book[-1]['exit_due']}. "
                        f"History for {m}: {st['history']}")
        for i, b in enumerate(book):
            if b["market"] == m and b.get("status") == "open" and today.isoformat() >= b["exit_due"] and bars:
                book[i] = grade(b, bars[-1][4])
                news.append(f"📏 COT event graded: {b['side']} {b['symbol']} {book[i]['ret_pct']:+}% after 8 weeks")
    state = {"t": time.time(), "asof": today.isoformat(), "markets": markets}
    await data_store.put(KEY_STATE, state)
    await data_store.put(KEY_BOOK, book)
    if notify and news:
        from services.owner_notify import send
        await send("\n".join(news + ["Context only — the COT watch is shadow-tracked, not traded. /cot"]))
    return {"state": state, "book": book, "summary": summary(book), "focus": summary(book, True),
            "others": summary(book, False), "news": news, "text": text(state, book)}


async def cached() -> Dict:
    from services import data_store
    state, _ = await data_store.get(KEY_STATE)
    book, _ = await data_store.get(KEY_BOOK)
    return {"state": state or {}, "book": book or [], "summary": summary(book or []),
            "focus": summary(book or [], True), "others": summary(book or [], False)}
