"""Currency-trend flag — is a trade long a currency trending WEAK, or short one trending STRONG (vs USD)?

Owner's rule (2 Dec 2026): the EUR/CHF + CAD/CHF sells were long CHF while USD/CHF trended up (CHF weak) and lost;
NZD/USD sell + EUR/NZD buy were short NZD while NZD/USD trended down and won. Proposed: block trades against the
currency's own trend.

TESTED FIRST (scripts/leg_trend_check.py, 15 crosses, 2006–2026, random daily entries, two exit plans, D and W
trends): trades AGAINST the quote currency's trend did BETTER, not worse (sniper plan −0.019R vs −0.053R daily;
CHF crosses −0.030R vs −0.058R); "long strong / short weak" was the WORST group. So it is NOT a block. The sniper
enters at chosen levels, not at random — only its own record can say if the rule fits it. This module FLAGS every
sniper card and the tracker records the tag, so /signals can compare with vs against on our own trades
(review at ~30–60 tagged trades).

Trend (from closes before today): daily +1 if close > SMA20 > SMA60, −1 if close < SMA20 < SMA60, else 0; weekly the
same on Friday closes with SMA10 / SMA30. Currency vs USD from its USD pair (inverted for USD/JPY, USD/CHF, USD/CAD);
USD from DXY. Free data only (EA bars, then the pool).
"""
import datetime as dt
import time
from typing import Dict, List, Optional, Tuple

USD_PAIR = {"EUR": ("EUR/USD", 1), "GBP": ("GBP/USD", 1), "AUD": ("AUD/USD", 1), "NZD": ("NZD/USD", 1),
            "JPY": ("USD/JPY", -1), "CHF": ("USD/CHF", -1), "CAD": ("USD/CAD", -1), "USD": ("DXY", 1)}
TTL_S = 6 * 3600
_cache: Dict[str, Tuple[float, Dict]] = {}


def trend(closes: List[float], a: int, b: int) -> int:
    if len(closes) < b:
        return 0
    ma, mb, c = sum(closes[-a:]) / a, sum(closes[-b:]) / b, closes[-1]
    return 1 if c > ma > mb else -1 if c < ma < mb else 0


def ccy_trends(daily: List[Tuple[dt.date, float]], invert: bool, today: Optional[dt.date] = None) -> Dict[str, int]:
    """Daily + weekly trend of the currency vs USD from (date, close) of its USD pair; only days before today."""
    today = today or dt.date.today()
    rows = sorted((d, (1 / c if invert else c)) for d, c in daily if d < today and c)
    closes = [c for _, c in rows]
    fridays = [c for d, c in rows if d.weekday() == 4]
    return {"D": trend(closes[-60:], 20, 60), "W": trend(fridays[-30:], 10, 30)}


def legs(symbol: str) -> Optional[Tuple[str, str]]:
    s = symbol.upper().replace("/", "")
    if len(s) == 6 and s[:3] in USD_PAIR and s[3:] in USD_PAIR:
        return s[:3], s[3:]
    return None


def tag(symbol: str, side: str, trends: Dict[str, Dict[str, int]]) -> Optional[Dict]:
    """Which currency the trade is long / short, their D / W trends, and the owner's two 'against' readings."""
    lg = legs(symbol)
    if not lg:
        return None
    base, quote = lg
    buy = side.upper() in ("BUY", "LONG")
    long_c, short_c = (base, quote) if buy else (quote, base)
    tl, ts = trends.get(long_c) or {}, trends.get(short_c) or {}
    tq = trends.get(quote) or {}
    q_stance = -1 if buy else 1                      # long base = short quote
    against_quote = any(q_stance * tq.get(f, 0) < 0 for f in ("D", "W"))
    against_any = any(tl.get(f, 0) < 0 or ts.get(f, 0) > 0 for f in ("D", "W"))
    word = {1: "strong", -1: "weak", 0: "flat"}

    def show(c, t):
        return f"{c} {word[t.get('D', 0)]} (D) / {word[t.get('W', 0)]} (W)"
    line = f"🧭 Currencies vs USD: long {show(long_c, tl)} · short {show(short_c, ts)}"
    if against_quote:                                 # the owner's rule keys on the QUOTE currency
        stance = "long" if q_stance > 0 else "short"
        state = "weak" if q_stance > 0 else "strong"
        line += (f"\n⚠️ Against the {quote} (quote) trend: {stance} {quote} while it trends {state} — owner's "
                 f"retracement rule. Flag only: the 20-y test found no edge in blocking it; tracked on our own trades.")
    return {"long": long_c, "short": short_c, "quote": quote, "long_trend": tl, "short_trend": ts,
            "against_quote": against_quote, "against_any": against_any, "line": line}


async def current() -> Dict[str, Dict[str, int]]:
    hit = _cache.get("v")
    if hit and time.time() - hit[0] < TTL_S:
        return hit[1]
    from services import broker_feed
    from services.price_pool import alt_values
    out: Dict[str, Dict[str, int]] = {}
    for ccy, (sym, k) in USD_PAIR.items():
        rows: List[Tuple[dt.date, float]] = []
        for f in (broker_feed.td_values, alt_values):
            try:
                d = await f(sym, "1day", 320)
            except Exception:
                d = None
            vals = (d or {}).get("values") or []
            if len(vals) > 200:
                rows = [(dt.date.fromisoformat(str(v["datetime"])[:10]), float(v["close"])) for v in vals]
                break
        out[ccy] = ccy_trends(rows, k < 0) if rows else {"D": 0, "W": 0}
    _cache["v"] = (time.time(), out)
    return out


async def for_trade(symbol: str, side: str) -> Optional[Dict]:
    try:
        return tag(symbol, side, await current())
    except Exception:
        return None
