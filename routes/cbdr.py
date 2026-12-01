"""CBDR (Central Bank Dealers Range) API — multi-window.

  GET  /cbdr/windows                list the configured session windows
  GET  /cbdr/{symbol}               box + SD levels for the latest completed
                                    window, e.g. /cbdr/USD/JPY?window=prelondon
  GET  /cbdr/{symbol}?price=..      also returns the bias read at that price
  POST /cbdr/alert/{symbol}         push the box + SD levels to Telegram
                                    (the pre-London cron calls this at 03:00 UTC)

window defaults to "cbdr" (2pm–8pm NY). Use window=prelondon for the 18:00–02:45
UTC pre-London box. SD extensions are symmetric: lower SDs floor a buy, upper
SDs cap a sell, same multiples.
"""

from __future__ import annotations

from typing import Optional

import httpx
from fastapi import APIRouter, HTTPException, Query
from decouple import config

from cbdr.engine import build_cbdr, read_bias, nearest_levels, prelondon_limits, WINDOWS
from services.cbdr_service import fetch_cbdr_window
from utils.price_fetcher import get_forex_price

router = APIRouter(prefix="/cbdr", tags=["cbdr"])

BOT_TOKEN = config("TELEGRAM_BOT_TOKEN", default=None) or config("BOT_TOKEN", default=None)
CHAT_ID = config("TELEGRAM_CHAT_ID", default=None)


async def _send(text: str) -> bool:
    if not BOT_TOKEN or not CHAT_ID:
        print("[cbdr] telegram not configured — skipping send")
        return False
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            await c.post(url, json={"chat_id": CHAT_ID, "text": text,
                                    "parse_mode": "Markdown"})
        return True
    except Exception as e:
        print(f"[cbdr] send failed: {e}")
        return False


async def _build(symbol: str, window: str, price: Optional[float]) -> dict:
    win = await fetch_cbdr_window(symbol, window)
    if not win:
        raise HTTPException(status_code=502,
                            detail=f"could not fetch CBDR window '{window}' for {symbol}")
    box = build_cbdr(win["high"], win["low"])
    out = {
        "symbol": symbol,
        "window": win["window"],
        "window_label": win["label"],
        "session": win["session"],
        "interval": win["interval"],
        "tz": win["tz"],
        "bars_used": win["bars"],
        "box": box.to_dict(),
    }
    if price is None:
        try:
            price = await get_forex_price(symbol)
        except Exception:
            price = None
    if price is not None:
        out["price"] = price
        out["bias"] = read_bias(price, box)
        out["nearest_levels"] = nearest_levels(price, box, n=3)
    return out


@router.get("/session/run")
async def session_run(notify: bool = Query(False)):
    """Asian box → London trades, steered by Monday's CBDR and options expiries."""
    from services.session_trader import run
    return await run(notify)


@router.get("/session/{base}/{quote}")
async def session_one(base: str, quote: str):
    from services.session_trader import run_one
    return await run_one(f"{base}/{quote}")


@router.get("/week/{base}/{quote}")
async def week_map(base: str, quote: str, notify: bool = Query(False)):
    """Monday's CBDR box → the week's SD map, direction from COT/retail (weekly profile
    as tiebreak). Sent automatically Monday 20:10 New York."""
    from services import weekly_map
    return await weekly_map.run(f"{base.upper()}/{quote.upper()}", notify)


@router.get("/windows")
async def windows():
    return {k: {"label": w.label, "tz": w.tz, "interval": w.interval}
            for k, w in WINDOWS.items()}


@router.get("/{symbol:path}")
async def cbdr(symbol: str, window: str = Query("cbdr"),
               price: Optional[float] = Query(None)):
    return await _build(symbol, window, price)


@router.post("/limits/{symbol:path}")
async def cbdr_limits(symbol: str, window: str = Query("prelondon"),
                      notify: bool = Query(False)):
    """Pre-London limit-order plan: buy −1SD, sell +1/+3SD, 1–1.5SD grey zone.

    Fires the 02:45-03:00 ET window's reversal-watch limits off the CBDR box.
    """
    out = await _build(symbol, window, None)
    box = build_cbdr(out["box"]["high"], out["box"]["low"])
    plan = prelondon_limits(box)
    from services.recon_service import drop_longs, gold_longs_locked
    locked = await gold_longs_locked(symbol)
    hidden = 0
    if locked:                                          # gold while DXY locks longs: sell levels only
        plan["orders"], hidden = drop_longs(plan["orders"])
    result = {"symbol": symbol, "window": out["window_label"],
              "session": out["session"], "longs_locked": locked, "hidden_buys": hidden, **plan}
    if notify:
        lines = [f"🎯 *Pre-London limits — {symbol}*  ({out['session']})", ""]
        for o in plan["orders"]:
            arrow = "🟢 BUY" if o["side"] == "long" else "🔴 SELL"
            kind = "stop" if o.get("kind", "").endswith("stop") else "limit"
            level = o["level"].replace("_stop", " stop")       # '_' would open Telegram italics
            lines.append(f"{arrow} {kind} `{px(symbol, o['entry'])}`  ({level}) — {o['reason']}")
        g = plan["grey_zone"]
        zone = lambda pair: "–".join(px(symbol, v) for v in pair if v is not None)   # noqa: E731
        grey = (f"sell {zone(g['sell_grey'])}" if locked
                else f"buy {zone(g['buy_grey'])}  ·  sell {zone(g['sell_grey'])}")
        lines += ["", f"⚪ Grey {g['sd_band'][0]:g}–{g['sd_band'][1]:g}SD {grey}", f"_{g['note']}_"]
        if hidden:
            lines.append(f"🔒 {hidden} buy level{'s' if hidden > 1 else ''} hidden — DXY locks gold longs (sells only)")
        result["sent"] = await _send("\n".join(lines))
    return result


def px(symbol: str, v) -> str:
    """Price at the instrument's normal precision (no 1.1013199999999999 floats)."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return str(v)
    s = symbol.upper().replace("/", "")
    if s.startswith(("BTC", "ETH", "DOGE", "SOL", "XRP", "ADA", "LTC", "BNB")) and abs(v) < 1000:
        return f"{v:.{6 if abs(v) < 1 else 4}f}"
    d = 2 if s.startswith(("XAU", "GOLD", "BTC", "XBT", "ETH")) or len(s) < 6 or not s[:6].isalpha() \
        else 3 if s[3:6] == "JPY" or s.startswith(("XAG", "SILVER")) else 5
    return f"{v:.{d}f}"


@router.post("/alert/{symbol:path}")
async def cbdr_alert(symbol: str, window: str = Query("prelondon")):
    """Build the box and push its SD levels to Telegram (cron-friendly)."""
    out = await _build(symbol, window, None)
    box = out["box"]
    lvl = box["levels"]
    lines = [
        f"📦 *CBDR — {out['window_label']}*  ({symbol}, {out['session']})",
        "",
        f"High {px(symbol, box['high'])}   Mid {px(symbol, box['mid'])}   Low {px(symbol, box['low'])}",
        f"Range {round(box['range'], 5)}  ·  {out['bars_used']} bars",
        "",
        "*Sell ceilings:*  " + "  ".join(f"{k} {px(symbol, lvl[k])}" for k in ("+1SD", "+2SD", "+3SD") if k in lvl),
        "*Buy floors:*     " + "  ".join(f"{k} {px(symbol, lvl[k])}" for k in ("-1SD", "-2SD", "-3SD") if k in lvl),
    ]
    if "bias" in out:
        lines += ["", f"_Now {out['price']} — {out['bias']['note']}_"]
    sent = await _send("\n".join(lines))
    return {"sent": sent, "symbol": symbol, "window": window, "session": out["session"]}
