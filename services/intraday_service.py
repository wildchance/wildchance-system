"""Intraday breach scanner — fetch 1h bars and detect fresh z-score stretches.

Glue between the pure intraday/engine.py and live data. Primary source is
TwelveData (dxy_service); Finnhub is a fallback so a symbol TwelveData can't
serve (or rate-limits) still gets scanned. The wider watch list is affordable
because two sources share the load.

The scan returns every fired breach; the route alerts only on `fresh` ones so a
pair that stays stretched for hours pings once, not every hour.
"""

from __future__ import annotations

from typing import List, Optional

from instruments.catalog import get as get_instrument
from intraday.engine import scan_closes, DEFAULT_WINDOW, DEFAULT_Z
from services.dxy_service import instrument_closes
from services import finnhub_service as fh

# Wider watch set now that Finnhub backs up TwelveData. FX + metals + indices.
DEFAULT_WATCH = [
    "USD/JPY", "EUR/USD", "GBP/USD", "USD/CAD", "AUD/USD", "USD/CHF",
    "EUR/JPY", "GBP/JPY", "XAU/USD", "XAG/USD", "NAS100", "US30",
]


def _payload_closes(d) -> Optional[List[float]]:
    """TwelveData-shaped payload (newest first) → closes oldest-first."""
    vals = sorted((d or {}).get("values") or [], key=lambda v: str(v.get("datetime")))
    out = []
    for v in vals:
        try:
            out.append(float(v["close"]))
        except (KeyError, TypeError, ValueError):
            continue
    return out or None


async def _closes(ins, interval: str, outputsize: int):
    """EA broker bars (free) → free price pool → TwelveData → Finnhub 1h candles, else None.
    The hourly scan used to spend 12 TwelveData credits an hour and queue behind the limiter."""
    try:
        from services import broker_feed
        c = _payload_closes(await broker_feed.td_values(ins.symbol, interval, outputsize))
        if c and len(c) >= outputsize * 0.8:
            return c, "broker"
    except Exception:
        pass
    try:
        from services.price_pool import alt_values
        c = _payload_closes(await alt_values(ins.symbol, interval, outputsize))
        if c and len(c) >= outputsize * 0.8:
            return c, "pool"
    except Exception:
        pass
    closes = await instrument_closes(ins.td_symbol, interval, outputsize)
    if closes:
        return closes, "twelvedata"
    # Finnhub fallback (FX pairs → OANDA candles). resolution "60" == 1h.
    if fh.configured():
        fc = await fh.forex_candles(ins.symbol, resolution="60", count=outputsize)
        if fc:
            return fc, "finnhub"
    return None, None


async def scan(symbols: Optional[List[str]] = None,
               window: int = DEFAULT_WINDOW,
               z_threshold: float = DEFAULT_Z,
               interval: str = "1h",
               outputsize: int = 60) -> List[dict]:
    """Scan each watched instrument's recent 1h closes for a z-score breach."""
    symbols = symbols or DEFAULT_WATCH
    import asyncio
    insts = [i for i in (get_instrument(s) for s in symbols) if i is not None]
    sem = asyncio.Semaphore(4)                      # free sources side by side (one after another took > 120 s)

    async def fetch(ins):
        async with sem:
            try:
                return await _closes(ins, interval, outputsize)
            except Exception:
                return None, None
    fetched = await asyncio.gather(*[fetch(i) for i in insts])
    results: List[dict] = []
    for ins, (closes, source) in zip(insts, fetched):
        if not closes:
            results.append({"symbol": ins.symbol, "ok": False, "reason": "no data"})
            continue
        b = scan_closes(closes, window=window, z_threshold=z_threshold).to_dict()
        b["symbol"] = ins.symbol
        b["source"] = source
        b["ok"] = True
        win = closes[-window:]
        if len(win) == window:                         # band stats for trade levels
            m = sum(win) / window
            b["mean"] = round(m, 6)
            b["sd"] = round((sum((x - m) ** 2 for x in win) / (window - 1)) ** 0.5, 6)
        results.append(b)
    import time as _t
    LAST_SCAN.update(t=_t.time(), z=z_threshold, window=window, results=results)
    return results


LAST_SCAN: dict = {"t": 0.0, "z": None, "window": None, "results": []}


def fresh_breaches(results: List[dict]) -> List[dict]:
    return [r for r in results if r.get("ok") and r.get("fresh")]


def format_alert(breaches: List[dict]) -> str:
    lines = ["⚡ *Intraday breach* (1h z-score)"]
    for b in breaches:
        arrow = "🔴 SELL lean" if b["lean"] == "SELL" else "🟢 BUY lean"
        lines.append(
            f"• {b['symbol']}  z {b['z']:+.2f}  {b['direction']}  →  {arrow}  "
            f"@ {b['last_close']}"
        )
    lines.append("_Watch list, not a trade — stretched markets. Open trades in profit on the other side: "
                 "consider partials._")
    return "\n".join(lines)
