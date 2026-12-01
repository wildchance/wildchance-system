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
# 20-year result per market for this exact trade (backtest 4: stop beyond the quarterly box + 1 ATR, 8 weeks)
HISTORY = {"JPY": "+1.68R/event (34)", "CL": "+1.93R (8, few)", "CAD": "+1.42R (24)", "NZD": "+1.04R (23)",
           "XAG": "+1.65R (26; Yahoo data caveat)", "GBP": "+0.35R (24)", "CHF": "−0.02R (16)",
           "AUD": "−0.18R (29)", "XAU": "−0.28R (21)", "EUR": "−0.27R (14) — euro crowds trend"}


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


def quarter_box(bars: List[tuple], on: dt.date) -> Optional[Dict]:
    """Body of the quarter's first monthly candle (Jan/Apr/Jul/Oct); in that month itself the previous
    quarter's (the month has not closed yet)."""
    qm = 3 * ((on.month - 1) // 3) + 1
    y, m = on.year, qm
    if on.month == qm:
        m, y = (qm - 3, y) if qm > 1 else (10, y - 1)
    mb = [b for b in bars if b[0].year == y and b[0].month == m]
    if len(mb) < 15 or mb[-1][4] == mb[0][1]:
        return None
    return {"low": min(mb[0][1], mb[-1][4]), "high": max(mb[0][1], mb[-1][4]), "month": f"{y}-{m:02d}"}


def atr20(bars: List[tuple]) -> Optional[float]:
    if len(bars) < 22:
        return None
    trs = [max(b[2], a[4]) - min(b[3], a[4]) for a, b in zip(bars[-21:-1], bars[-20:])]
    return sum(trs) / len(trs)


def trade_plan(side: str, entry: float, qb: Optional[Dict], atr: Optional[float]) -> Optional[Dict]:
    """Backtest 4's structure: stop beyond the quarterly box by 1 × ATR20; hold 8 weeks (1R = entry − stop).
    2006–2026: +0.76R per event (t 3.2), out-of-sample +0.56R; robust from 0.5 to 2 ATR and 4 to 13 weeks."""
    if not qb or not atr:
        return None
    stop = (min(entry, qb["low"]) - atr) if side == "BUY" else (max(entry, qb["high"]) + atr)
    r = abs(entry - stop)
    return {"stop": stop, "risk": r, "quarter_box": qb} if r > 0 else None


def grade(entry: Dict, price: float, after: Optional[List[tuple]] = None) -> Dict:
    """Close the shadow trade: −1R if any daily bar since entry touched the stop, else at ``price``."""
    sgn = 1 if entry["side"] == "BUY" else -1
    exit_px, how = price, "8 weeks"
    if entry.get("stop") and after:
        for b in after:
            if (b[3] <= entry["stop"]) if sgn > 0 else (b[2] >= entry["stop"]):
                exit_px, how = entry["stop"], f"stopped {b[0].isoformat()}"
                break
    out = {**entry, "status": "closed", "exit": exit_px, "exit_how": how,
           "ret_pct": round(100 * sgn * (exit_px / entry["entry"] - 1), 2)}
    if entry.get("risk"):
        out["r"] = round(sgn * (exit_px - entry["entry"]) / entry["risk"], 2)
    return out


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
    rs = [b["r"] for b in closed if "r" in b]
    return {"events": len(book), "open": sum(b.get("status") == "open" for b in book), "closed": len(closed),
            "hit_pct": round(100 * sum(r > 0 for r in rets) / len(rets)) if rets else None,
            "avg_ret_pct": round(sum(rets) / len(rets), 2) if rets else None,
            "avg_r": round(sum(rs) / len(rs), 2) if rs else None, "review_at": 60}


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
        lines.append(f"⏳ {b['side']} {b['symbol']} @ {b['entry']:g}" + (f" · stop {b['stop']:.5g}" if b.get("stop") else "")
                     + f" since {b['entry_date']} · grade {b['exit_due']}")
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
        # only the scheduled (notify) run records events and grades — a look (/cot, ?notify=false) never
        # writes the book, so no event is ever recorded without its alert and ladder
        if notify and st["event"] and bars and not any(b["key"] == key for b in book):
            plan = trade_plan(st["trade_side"], bars[-1][4], quarter_box(bars, today), atr20(bars)) or {}
            book.append({"key": key, "market": m, "symbol": symbol, "side": st["trade_side"], "report": st["report"],
                         "entry_date": today.isoformat(), "entry": bars[-1][4], "index": st["index"],
                         "box_pos": st["box"]["pos"], "status": "open", **plan,
                         "exit_due": (today + dt.timedelta(days=HOLD_DAYS)).isoformat()})
            if plan:
                from services import signal_ladder
                e0, r0 = bars[-1][4], plan["risk"]
                sg = 1 if st["trade_side"] == "BUY" else -1
                await signal_ladder.safe_send(symbol, st["trade_side"], e0, plan["stop"],
                                              [e0 + sg * k * r0 for k in (1, 2, 3)], f"COT watch · {m} (8-week hold)",
                                              council=False, key=f"cot:{key}")
            news.append(f"🎯 New COT event: {st['trade']} @ {bars[-1][4]:g}"
                        + (f" · stop {plan['stop']:.5g} (quarterly box + 1 ATR)" if plan else "")
                        + f" — crowd {st['crowd']} (index {st['index']:.0f}), yearly box {st['box']['pos']:+.2f}. "
                        f"Shadow, graded {book[-1]['exit_due']}. History for {m}: {st['history']}")
        for i, b in enumerate(book):
            if not notify or b["market"] != m or b.get("status") != "open" or not bars:
                continue
            after = [x for x in bars if x[0].isoformat() > b["entry_date"]]
            stopped = b.get("stop") and any((x[3] <= b["stop"]) if b["side"] == "BUY" else (x[2] >= b["stop"])
                                            for x in after)
            if stopped or today.isoformat() >= b["exit_due"]:
                book[i] = grade(b, bars[-1][4], after)
                g = book[i]
                news.append(f"📏 COT event graded: {b['side']} {b['symbol']} {g['ret_pct']:+}%"
                            + (f" ({g['r']:+}R)" if "r" in g else "") + f" — {g['exit_how']}")
    state = {"t": time.time(), "asof": today.isoformat(), "markets": markets}
    await data_store.put(KEY_STATE, state)
    if notify:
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
