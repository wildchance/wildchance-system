#!/usr/bin/env python3
"""
WILDCHANCE CONFLUENCE ENGINE — data backbone
=============================================
Three-tier cadence that feeds engine.html (writes a feed.json the dashboard reads).

  Tier 1  every 6h   -> live prices + sentiment delta (fast)
  Tier 2  daily      -> ForexFactory calendar/price scrape + myfxbook retail scrape
  Tier 3  weekly     -> CFTC COT (Traders in Financial Futures), released Fri ~15:30 ET

Design notes
------------
* COT is the slow, dominant layer. Retail (myfxbook) and price (FF) adjust conviction/timing.
* Signal = contrarian fade of retail crowd extremes, CONFIRMED by COT institutional direction,
  TRIGGERED by events (e.g. NFP surprise).
* This file is a backbone: the .fetch_* functions show exactly where each source plugs in.
  Web scraping ToS vary — prefer official endpoints (CFTC Socrata API is free & legal) and
  your broker's price feed. myfxbook/ForexFactory: respect robots.txt / use their widgets/API.

Setup (credentials live in the environment, never in this file):
  export TWELVEDATA_KEY=your_key
  export MYFXBOOK_EMAIL=you@email.com
  export MYFXBOOK_PASSWORD=your_password

Run manually:
  python wildchance_scraper.py --tier weekly
  python wildchance_scraper.py --tier daily
  python wildchance_scraper.py --tier 6h

Schedule (Linux/macOS cron — `crontab -e`). Put the exports in the crontab too,
or source a ~/.wildchance.env file, since cron runs with a bare environment:
  TWELVEDATA_KEY=your_key
  MYFXBOOK_EMAIL=you@email.com
  MYFXBOOK_PASSWORD=your_password
  CD=/full/path/to/engine
  0 */6 * * *   cd $CD && /usr/bin/python3 wildchance_scraper.py --tier 6h    >> wc.log 2>&1
  30 6 * * *    cd $CD && /usr/bin/python3 wildchance_scraper.py --tier daily  >> wc.log 2>&1
  0 21 * * 5    cd $CD && /usr/bin/python3 wildchance_scraper.py --tier weekly >> wc.log 2>&1
  # weekly runs Fri 21:00 local, after CFTC's ~15:30 ET COT release.

Schedule (Windows Task Scheduler): create three Basic Tasks, each running
  python.exe  with arguments  wildchance_scraper.py --tier {6h|daily|weekly}
  "Start in" set to the engine folder. Set the env vars under the task's
  account (setx TWELVEDATA_KEY ... etc.) so they're visible to the task.

Serve the dashboard from the same folder so it can read feed.json:
  python -m http.server 8000   ->   http://localhost:8000/wildchance_engine.html
"""

import argparse, json, os, datetime as dt
from pathlib import Path

OUT = Path("feed.json")

# ---- Twelve Data (live prices) ----
# SECURITY: key comes from the environment ONLY — no literal in this file.
#   export TWELVEDATA_KEY=your_key
# Accepts TWELVEDATA_API_KEY too, the name the rest of the system (.env) uses,
# so a single key works for both the FastAPI app and this engine.
# If unset, fetch_prices() falls back to the price snapshot instead of failing.
TWELVEDATA_KEY = os.environ.get("TWELVEDATA_KEY") or os.environ.get("TWELVEDATA_API_KEY", "")

# Price snapshot used only if the API call fails (ForexFactory quotes, Jun-5 2026).
PRICE_FALLBACK = {
    "EUR/USD": 1.15233, "GBP/USD": 1.33383, "USD/JPY": 160.236,
    "USD/CAD": 1.39402, "AUD/USD": 0.70416, "USD/CHF": 0.79625,
    "XAU/USD": 4325.66,
}

# ---- myfxbook (retail sentiment / Community Outlook) ----
# SECURITY: credentials come from environment variables ONLY — never hardcode them.
#   export MYFXBOOK_EMAIL="you@email.com"
#   export MYFXBOOK_PASSWORD="..."
# If either is unset, fetch_retail() uses the snapshot fallback instead of failing.
MYFXBOOK_EMAIL = os.environ.get("MYFXBOOK_EMAIL", "")
MYFXBOOK_PASSWORD = os.environ.get("MYFXBOOK_PASSWORD", "")

# Retail snapshot fallback (myfxbook Community Outlook, Jun-5 2026).
RETAIL_FALLBACK = {
    "EUR/USD": {"long_pct": 60, "short_pct": 40},
    "GBP/USD": {"long_pct": 61, "short_pct": 39},
    "USD/JPY": {"long_pct": 30, "short_pct": 70},
    "USD/CAD": {"long_pct": 42, "short_pct": 58},
    "AUD/USD": {"long_pct": 55, "short_pct": 45},
    "USD/CHF": {"long_pct": 38, "short_pct": 62},
    "XAU/USD": {"long_pct": 73, "short_pct": 27},
}

# ---- Gold COT cohort choice ----
# The COMEX disaggregated report has two camps you can confirm signals against:
#   "managed_money"  -> follow speculative funds (same philosophy as FX Leveraged Money).
#                       Consistent with the rest of the engine; gold is treated like FX.
#   "commercial"     -> follow Producer/Merchant hedgers ("smart money"), i.e. FADE the
#                       Managed Money crowd. Many gold COT traders prefer this.
# This only changes which net goes into the engine's `lev` (direction) field for gold.
GOLD_COT_COHORT = os.environ.get("GOLD_COT_COHORT", "managed_money")  # or "commercial"

# ---- your watchlist: pair -> (cot_market_code, sign mapping COT base-ccy dir to PAIR dir) ----
# sign = +1 if a long base-ccy COT means the PAIR goes up; -1 if it inverts (e.g. USDJPY).
WATCH = {
    "EUR/USD": dict(cot="EURO FX",          sign=+1),
    "GBP/USD": dict(cot="BRITISH POUND",    sign=+1),
    "USD/JPY": dict(cot="JAPANESE YEN",     sign=-1),
    "USD/CAD": dict(cot="CANADIAN DOLLAR",  sign=-1),
    "AUD/USD": dict(cot="AUSTRALIAN DOLLAR",sign=+1),
    "USD/CHF": dict(cot="SWISS FRANC",      sign=-1),
    "XAU/USD": dict(cot=None,               sign=+1),  # gold lives in the commodity COT report
}


# ============================================================================
# TIER 3 — WEEKLY: CFTC COT  (use the free Socrata API, no scraping needed)
# ============================================================================
def fetch_cot():
    """
    CFTC Traders in Financial Futures (TFF). Free Socrata endpoint:
      https://publicreporting.cftc.gov/resource/gpe5-46if.json
    Filter by market_and_exchange_names, order by report_date desc.

    Returns: {code: [ {d, lev, am, levL, levS, oi, chgOI}, ... 26 weeks ]}
    """
    import urllib.request, urllib.parse
    base = "https://publicreporting.cftc.gov/resource/gpe5-46if.json"
    out = {}
    name_map = {
        "EUR": "EURO FX - CHICAGO MERCANTILE EXCHANGE",
        "GBP": "BRITISH POUND - CHICAGO MERCANTILE EXCHANGE",
        "JPY": "JAPANESE YEN - CHICAGO MERCANTILE EXCHANGE",
        "CAD": "CANADIAN DOLLAR - CHICAGO MERCANTILE EXCHANGE",
        "AUD": "AUSTRALIAN DOLLAR - CHICAGO MERCANTILE EXCHANGE",
        "CHF": "SWISS FRANC - CHICAGO MERCANTILE EXCHANGE",
    }
    for code, market in name_map.items():
        q = {
            "$where": f"market_and_exchange_names='{market}'",
            "$order": "report_date_as_yyyy_mm_dd DESC",
            "$limit": "26",
        }
        url = base + "?" + urllib.parse.urlencode(q)
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                rows = json.load(r)
        except Exception as e:
            print(f"[COT] {code} fetch failed: {e}")
            continue
        series = []
        for r in reversed(rows):  # oldest -> newest
            levL = int(float(r.get("lev_money_positions_long", 0)))
            levS = int(float(r.get("lev_money_positions_short", 0)))
            amL  = int(float(r.get("asset_mgr_positions_long", 0)))
            amS  = int(float(r.get("asset_mgr_positions_short", 0)))
            series.append({
                "d": r["report_date_as_yyyy_mm_dd"][:10],
                "lev": levL - levS, "am": amL - amS,
                "levL": levL, "levS": levS,
                "oi": int(float(r.get("open_interest_all", 0))),
                "chgOI": int(float(r.get("change_in_open_interest_all", 0))),
            })
        out[code] = series
        print(f"[COT] {code}: {len(series)} weeks, latest {series[-1]['d']} net={series[-1]['lev']}")
    return out


def fetch_gold_cot():
    """
    Gold isn't in the Traders-in-Financial-Futures report — it lives in the
    DISAGGREGATED commodity COT (COMEX). Free Socrata endpoint:
      https://publicreporting.cftc.gov/resource/72hh-3qpy.json   (futures-only)
    The speculative cohort there is "Managed Money" (the commodity analogue of
    the Leveraged Money cohort in TFF), so we map it onto the same {lev,...}
    shape the engine already understands.

    Returns: {"XAU": [ {d, lev, am, levL, levS, oi, chgOI}, ...26 weeks ]} or {}.
      lev  = Managed Money net   (spec positioning, analogous to TFF Lev Money)
      am   = Producer/Merchant net (commercial hedgers — the "smart money" leg)
    """
    import urllib.request, urllib.parse
    base = "https://publicreporting.cftc.gov/resource/72hh-3qpy.json"
    market = "GOLD - COMMODITY EXCHANGE INC."
    q = {
        "$where": f"market_and_exchange_names='{market}'",
        "$order": "report_date_as_yyyy_mm_dd DESC",
        "$limit": "26",
    }
    url = base + "?" + urllib.parse.urlencode(q)
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            rows = json.load(r)
    except Exception as e:
        print(f"[COT] XAU (gold) fetch failed: {e}")
        return {}
    series = []
    for r in reversed(rows):  # oldest -> newest
        mmL = int(float(r.get("m_money_positions_long_all", 0)))
        mmS = int(float(r.get("m_money_positions_short_all", 0)))
        pmL = int(float(r.get("prod_merc_positions_long", 0)))
        pmS = int(float(r.get("prod_merc_positions_short", 0)))
        mm_net = mmL - mmS          # Managed Money (speculative)
        pm_net = pmL - pmS          # Producer/Merchant (commercial hedgers)
        # `lev` is the DIRECTION field the engine reads. Pick the cohort per config.
        if GOLD_COT_COHORT == "commercial":
            lev_net, levL_, levS_ = pm_net, pmL, pmS
            am_net = mm_net          # keep the other camp visible in `am`
        else:  # managed_money (default) — gold treated like FX spec money
            lev_net, levL_, levS_ = mm_net, mmL, mmS
            am_net = pm_net
        series.append({
            "d": r["report_date_as_yyyy_mm_dd"][:10],
            "lev": lev_net, "am": am_net,
            "levL": levL_, "levS": levS_,
            "oi": int(float(r.get("open_interest_all", 0))),
            "chgOI": int(float(r.get("change_in_open_interest_all", 0))),
        })
    if not series:
        print("[COT] XAU (gold): no rows returned")
        return {}
    print(f"[COT] XAU (gold, {GOLD_COT_COHORT}): {len(series)} weeks, "
          f"latest {series[-1]['d']} net={series[-1]['lev']}")
    return {"XAU": series}
_retail_cache = {"data": None, "t": 0.0}
_RETAIL_TTL = 6 * 3600            # myfxbook throttles repeated logins — reuse a good read


def _neutral_retail():
    """No live/recent data → NEUTRAL 50/50 flagged stale (never a June snapshot passed
    off as current, which would bias every contrarian read)."""
    return {p: {"long_pct": 50, "short_pct": 50, "stale": True} for p in WATCH}


def retail_status():
    import time as _time
    t = _retail_cache["t"]
    return {"cached": _retail_cache["data"] is not None,
            "age_min": round((_time.time() - t) / 60, 1) if t else None}


def fetch_retail():
    """
    myfxbook Community Outlook via the official API (login → outlook → logout).
    Order: 6h cache → live API → last good read (≤3 days, flagged stale) → neutral.
    Maps myfxbook symbol names (EURUSD, XAUUSD, ...) to our WATCH pairs.

    NOTE: the iframe/<script> widgets you copied are display-only — JS can't read
    cross-domain iframe content — so this API path is what actually feeds signals.
    """
    import time as _time
    import urllib.request, urllib.parse
    now = _time.time()
    if _retail_cache["data"] is not None and now - _retail_cache["t"] < _RETAIL_TTL:
        return {k: dict(v) for k, v in _retail_cache["data"].items()}

    def _fallback(why):
        print(f"[RETAIL] {why}")
        if _retail_cache["data"] is not None and now - _retail_cache["t"] < 3 * 86400:
            return {k: dict(v, stale=True) for k, v in _retail_cache["data"].items()}
        return _neutral_retail()

    if not (MYFXBOOK_EMAIL and MYFXBOOK_PASSWORD):
        return _fallback("MYFXBOOK_EMAIL/PASSWORD not set — neutral")
    base = "https://www.myfxbook.com/api"

    def _get(path, params):
        url = f"{base}/{path}?" + urllib.parse.urlencode(params)
        with urllib.request.urlopen(url, timeout=30) as r:
            return json.load(r)

    session = None
    try:
        login = _get("login.json", {"email": MYFXBOOK_EMAIL, "password": MYFXBOOK_PASSWORD})
        if login.get("error"):
            return _fallback(f"login failed: {login.get('message')}")
        session = login["session"]
        data = _get("get-community-outlook.json", {"session": session})
        if data.get("error"):
            return _fallback(f"outlook failed: {data.get('message')}")
        want = {p.replace("/", ""): p for p in WATCH}
        out = {}
        for sym in data.get("symbols", []):
            pair = want.get(sym.get("name", ""))
            if not pair:
                continue
            lp = round(float(sym.get("longPercentage", 0)))
            sp = round(float(sym.get("shortPercentage", 100 - lp)))
            out[pair] = {"long_pct": lp, "short_pct": sp}
        if not out:
            return _fallback("outlook returned no watchlist symbols")
        for p in WATCH:                                   # missing pair → neutral, flagged
            out.setdefault(p, {"long_pct": 50, "short_pct": 50, "stale": True})
        _retail_cache.update(data=out, t=now)
        print(f"[RETAIL] myfxbook: {len(out)} pairs live")
        return {k: dict(v) for k, v in out.items()}
    except Exception as e:
        return _fallback(f"myfxbook error ({e})")
    finally:
        if session:
            try:
                _get("logout.json", {"session": session})
            except Exception:
                pass

CALENDAR_FALLBACK = [
    {"date": "2026-06-05", "ccy": "USD", "event": "Non-Farm Employment Change",
     "actual": 172, "forecast": 85, "previous": 179, "impact": "high"},
    {"date": "2026-06-05", "ccy": "USD", "event": "Unemployment Rate",
     "actual": 4.3, "forecast": 4.3, "previous": 4.3, "impact": "high"},
    {"date": "2026-06-05", "ccy": "USD", "event": "Average Hourly Earnings m/m",
     "actual": 0.3, "forecast": 0.3, "previous": 0.2, "impact": "high"},
    {"date": "2026-06-05", "ccy": "CAD", "event": "Employment Change",
     "actual": 87.8, "forecast": 10.6, "previous": -17.7, "impact": "high"},
]

def _num(v):
    """Parse FF calendar strings into numbers.
    Jobs-style values use K as the base unit (the scale score_nfp expects):
      '172K'->172, '1.2M'->1200, '4.3%'->4.3, '-17.7K'->-17.7, ''->None.
    """
    if v is None:
        return None
    s = str(v).strip()
    if s in ("", "-"):
        return None
    s = s.replace("%", "").replace(",", "").replace("<", "").replace(">", "")
    # K is the base unit; M = 1000*K, B = 1e6*K
    scale = 1.0
    if s and s[-1] in "KkMmBb":
        scale = {"k": 1.0, "m": 1e3, "b": 1e6}[s[-1].lower()]
        s = s[:-1]
    try:
        return round(float(s) * scale, 4)
    except ValueError:
        return None

# Calendar state. The ForexFactory/FairEconomy JSON rate-limits cloud IPs; previously
# a failure silently returned CALENDAR_FALLBACK (a June 2026 snapshot) as if it were
# this week — so the news guard checked the wrong week. Now: cache good fetches,
# fall back to the EA-pushed MT5 calendar, then to the last good fetch (≤7 days),
# and otherwise return [] (stale data is never presented as current).
_CAL_TTL = 3600
_cal_cache = {"events": None, "t": 0.0, "source": None}
_ea_cal = {"events": [], "t": 0.0}


def set_ea_calendar(raw_events):
    """Store the MT5 calendar pushed by the EA (normalised to the feed's shape)."""
    import datetime as _dt
    import time as _time
    out = []
    for e in raw_events or []:
        try:
            when = _dt.datetime.fromtimestamp(int(e["t"]), tz=_dt.timezone.utc)
        except (KeyError, TypeError, ValueError):
            continue
        out.append({"date": when.strftime("%Y-%m-%d"), "time_utc": when.strftime("%H:%M"),
                    "ccy": str(e.get("ccy", "")).upper(), "event": str(e.get("event", "")),
                    "actual": _num(e.get("actual")), "forecast": _num(e.get("forecast")),
                    "previous": _num(e.get("previous")),
                    "impact": str(e.get("impact", "")).lower(), "source": "mt5"})
    _ea_cal["events"], _ea_cal["t"] = out, _time.time()
    return len(out)


def calendar_status():
    import time as _time
    now = _time.time()
    return {"feed_cached": _cal_cache["events"] is not None,
            "feed_age_min": round((now - _cal_cache["t"]) / 60, 1) if _cal_cache["t"] else None,
            "feed_source": _cal_cache["source"],
            "ea_events": len(_ea_cal["events"]),
            "ea_age_min": round((now - _ea_cal["t"]) / 60, 1) if _ea_cal["t"] else None,
            "high_impact_next": [e for e in _ea_cal["events"] if e["impact"] == "high"][:15]}


def fetch_calendar():
    """
    This week's economic calendar, normalised to {date, ccy, event, actual, forecast,
    previous, impact}. Order: fresh cache (1h) → FairEconomy ForexFactory JSON →
    EA-pushed MT5 calendar (≤24h old) → last good feed fetch (≤7 days) → [].

    Note: jobs prints like '172K' are normalized to 172 (thousands) to match the
    snapshot scale the NFP scorer expects.
    """
    import time as _time
    import urllib.request
    now = _time.time()
    if _cal_cache["events"] is not None and now - _cal_cache["t"] < _CAL_TTL:
        return [dict(e) for e in _cal_cache["events"]]
    url = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
    try:
        if now < _cal_block["until"]:                     # FF said 429: leave it alone for a while
            raise RuntimeError(f"ForexFactory rate-limited — backing off until "
                               f"{_time.strftime('%H:%M', _time.gmtime(_cal_block['until']))} UTC")
        req = urllib.request.Request(url, headers={"User-Agent": "wildchance-engine/1.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = json.load(r)
        events = [{
            "date": (it.get("date", "") or "")[:10],
            "ccy": it.get("country", ""),       # feed uses "country" for the currency code
            "event": it.get("title", ""),
            "actual": _num(it.get("actual")),
            "forecast": _num(it.get("forecast")),
            "previous": _num(it.get("previous")),
            "impact": (it.get("impact", "") or "").lower(),
        } for it in raw]
        if events:
            _cal_cache.update(events=events, t=now, source="forexfactory")
            highs = sum(1 for e in events if e["impact"] in ("high", "red"))
            print(f"[CAL] faireconomy: {len(events)} events ({highs} high-impact)")
            return [dict(e) for e in events]
        print("[CAL] calendar returned 0 events")
    except Exception as e:
        if "429" in str(e):
            _cal_block["until"] = now + 900               # 15 min — every caller shares this back-off
        print(f"[CAL] ForexFactory feed failed ({e})")
    if _ea_cal["events"] and now - _ea_cal["t"] < 24 * 3600:
        print(f"[CAL] using EA/MT5 calendar ({len(_ea_cal['events'])} events)")
        return [dict(e) for e in _ea_cal["events"]]
    if _cal_cache["events"] is not None and now - _cal_cache["t"] < 7 * 86400:
        print("[CAL] using last good ForexFactory fetch")
        return [dict(e) for e in _cal_cache["events"]]
    stored = _stored_calendar()                           # the persisted calendar (econ_calendar, DB)
    if stored:
        print(f"[CAL] using the stored calendar ({len(stored)} events)")
        return stored
    print("[CAL] no calendar source available — returning none (not stale data)")
    return []


_cal_block = {"until": 0.0}


def _stored_calendar():
    """econ_calendar's persisted events (refreshed 4×/day, survives restarts), in this module's shape."""
    try:
        from services import econ_calendar as ec
        return [{"date": str(e.get("time_utc", ""))[:10], "ccy": e.get("ccy", ""), "event": e.get("title", ""),
                 "actual": _num(e.get("actual")), "forecast": _num(e.get("forecast")),
                 "previous": _num(e.get("previous")), "impact": str(e.get("impact", "")).lower()}
                for e in ec._events]
    except Exception:
        return []


# ============================================================================
# TIER 1 — 6H: live prices + sentiment delta
# ============================================================================
MAIN_LOOP = None                # the API's event loop (set at startup) — see _pool_fill
PRICE_STATUS = {"live": True}   # False → the last fetch fell back to PRICE_FALLBACK


def _pool_fill(symbols, out):
    """Fill missing prices from the free pool (EA bars → Yahoo / Kraken / Tiingo / PAXG)
    so a TwelveData budget miss never puts the hardcoded snapshot in the chat."""
    import asyncio

    async def one(sym):
        from services.price_pool import alt_values
        from services import broker_feed
        try:
            b = await broker_feed.td_values(sym, "1min", 2, "UTC") or await broker_feed.td_values(sym, "15min", 2, "UTC")
        except Exception:
            b = None
        d = b or await alt_values(sym, "1min", 2)
        return (float(d["values"][0]["close"]), (d.get("source") or "broker")) if d and d.get("values") else None

    async def run():
        return await asyncio.gather(*(one(s) for s in symbols), return_exceptions=True)
    try:
        # Run on the app's own loop when there is one: a private asyncio.run loop would
        # leave pooled DB/HTTP connections bound to a dead loop ("attached to a
        # different loop" 500s in later requests).
        loop = MAIN_LOOP
        on_main = False
        try:
            on_main = asyncio.get_running_loop() is loop
        except RuntimeError:
            pass
        if loop is not None and loop.is_running() and not on_main:
            res = asyncio.run_coroutine_threadsafe(run(), loop).result(timeout=90)
        else:
            res = asyncio.run(run())
    except Exception as e:
        print(f"[PRICE] pool fill failed: {e}")
        return 0
    n = 0
    for sym, r in zip(symbols, res):
        if isinstance(r, tuple):
            out[sym] = r[0]
            n += 1
            try:
                from services.freshness import record
                record(sym, r[1])
            except Exception:
                pass
    return n


def _fallback_prices(symbols):
    """TwelveData failed: the pool first, the hardcoded snapshot only for what it can't fill."""
    out = {}
    got = _pool_fill(symbols, out)
    PRICE_STATUS["live"] = got == len(symbols)
    PRICE_STATUS["source"] = "pool" if got else "snapshot"
    for pair in symbols:
        out.setdefault(pair, PRICE_FALLBACK[pair])
    print(f"[PRICE] pool filled {got}/{len(symbols)} symbols")
    return out


def fetch_prices():
    """
    Live prices from Twelve Data /price (batch). Returns {pair: float}.
    Falls back to PRICE_FALLBACK on any error so the engine never starves.

    Free-tier note: 8 req/min, 800/day. We send ONE batched request for all
    symbols (counts as 7 credits — one per symbol — so a 6h cadence is well safe).
    Batch response shape: {"EUR/USD": {"price": "1.15"}, "GBP/USD": {...}, ...}
    Single-symbol shape:  {"price": "1.15"}
    Error shape:          {"code": 4xx, "message": "...", "status": "error"}
    """
    import urllib.request, urllib.parse
    if not TWELVEDATA_KEY:
        print("[PRICE] TWELVEDATA_KEY not set — using the free pool")
        return _fallback_prices(list(WATCH.keys()))
    symbols = list(WATCH.keys())
    url = ("https://api.twelvedata.com/price?symbol="
           + urllib.parse.quote(",".join(symbols))
           + "&apikey=" + TWELVEDATA_KEY)
    try:
        from services.td_limiter import acquire_sync
        if not acquire_sync(credits=len(symbols)):     # 1 credit per symbol in a batch
            print("[PRICE] TwelveData budget full — using the free pool")
            return _fallback_prices(symbols)
    except ImportError:
        pass
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            data = json.load(r)
    except Exception as e:
        print(f"[PRICE] Twelve Data fetch failed ({e}) — using the free pool")
        return _fallback_prices(symbols)

    # API-level error returned as 200 with a status field
    if isinstance(data, dict) and data.get("status") == "error":
        print(f"[PRICE] Twelve Data error: {data.get('message')} — using the free pool")
        if "for the day" in str(data.get("message", "")):
            try:
                from services import td_limiter as _tl
                _tl._persist["exhausted_until"] = _tl.next_utc_midnight()
                _tl._persist["dirty"] = True
            except Exception:
                pass
        return _fallback_prices(symbols)

    PRICE_STATUS["live"] = True
    PRICE_STATUS["source"] = "twelvedata"
    out = {}
    if len(symbols) == 1 and "price" in data:           # single-symbol shape
        out[symbols[0]] = float(data["price"])
    else:                                                # batch shape
        for pair in symbols:
            node = data.get(pair)
            if isinstance(node, dict) and "price" in node:
                try:
                    out[pair] = float(node["price"])
                except (TypeError, ValueError):
                    pass
    try:                                                # real prices → freshness guard
        from services.freshness import record
        for pair in out:
            record(pair, "twelvedata")
    except Exception:
        pass
    missing = [p for p in symbols if p not in out]
    if missing:
        _pool_fill(missing, out)
    # backfill any missing symbol from the snapshot so downstream never KeyErrors
    for pair in symbols:
        out.setdefault(pair, PRICE_FALLBACK[pair])
    got = sum(1 for p in symbols if out[p] != PRICE_FALLBACK.get(p))
    print(f"[PRICE] Twelve Data: {len(out)} symbols ({got} live)")
    return out


# ============================================================================
# SIGNAL ENGINE  (mirror of the dashboard logic, server-side)
# ============================================================================
def pct_rank(arr, val):
    return sum(1 for x in arr if x <= val) / len(arr) if arr else 0.5

def cot_state(cot_by_code, base_code):
    s = cot_by_code.get(base_code)
    if not s:
        return None
    last, prev = s[-1], s[-2]
    nets = [r["lev"] for r in s]
    return {"net": last["lev"], "dwk": last["lev"] - prev["lev"],
            "rank": pct_rank(nets, last["lev"]), "dir": 1 if last["lev"] > 0 else -1}

def base_code(pair):
    # map pair -> COT base ccy code we stored
    m = {"EUR/USD": "EUR", "GBP/USD": "GBP", "USD/JPY": "JPY",
         "USD/CAD": "CAD", "AUD/USD": "AUD", "USD/CHF": "CHF", "XAU/USD": "XAU"}
    return m.get(pair)

NO_COT_CONF_CAP = 80   # below autoalert's 85: retail alone can't fire a top-grade card


def evaluate(pair, price, retail, cot_by_code):
    rl = retail["long_pct"]; rs = retail["short_pct"]
    extreme = max(rl, rs)
    retail_dir = 1 if rl > rs else -1
    contrarian = -retail_dir
    c = cot_state(cot_by_code, base_code(pair))
    sign = WATCH[pair]["sign"]
    cot_pair_dir = c["dir"] * sign if c else 0
    agree = (contrarian == cot_pair_dir) if c else False
    if extreme < 58:
        verdict, conf = "FLAT", max(8, int(40 + (extreme - 50) * 1.4))
    elif c and not agree:
        verdict, conf = "WATCH", max(8, int(35 + (extreme - 60) * 1.2))
    else:
        verdict = "LONG" if contrarian > 0 else "SHORT"
        conf = int(50 + (extreme - 50) * 1.6 + (abs(c["rank"] - 0.5) * 40 if c else 0))
    conf = max(8, min(94, conf))
    if not c:                        # retail-only read: never "top grade" without COT
        conf = min(conf, NO_COT_CONF_CAP)
    return {"pair": pair, "price": price, "retail_long": rl, "retail_extreme": extreme,
            "cot_missing": not c,
            "contrarian": "long" if contrarian > 0 else "short",
            "cot_net": c["net"] if c else None, "cot_dwk": c["dwk"] if c else None,
            "cot_rank": round(c["rank"], 2) if c else None,
            "verdict": verdict, "confidence": conf, "cot_agrees": agree}

def score_nfp(events, signals):
    # pick the most recent NFP entry that actually has an actual + forecast
    nfps = [e for e in events if "Non-Farm" in (e.get("event") or "")
            and e.get("actual") is not None and e.get("forecast") is not None]
    if not nfps:
        return {}
    nfp = sorted(nfps, key=lambda e: e.get("date", ""))[-1]
    surprise = round(nfp["actual"] - nfp["forecast"], 2)
    usd_dir = 1 if surprise > 0 else -1  # hot NFP -> USD up
    return {"date": nfp.get("date"), "actual": nfp["actual"], "forecast": nfp["forecast"],
            "previous": nfp.get("previous"),
            "surprise_k": surprise, "usd_direction": "up" if usd_dir > 0 else "down",
            "beat_pct": round(surprise / nfp["forecast"] * 100) if nfp["forecast"] else None,
            "note": "Hot print pushes Fed cuts further out -> USD bid; "
                    "confirm against COT before fading retail."}


def run(tier):
    feed = {}
    if OUT.exists():
        try: feed = json.loads(OUT.read_text())
        except Exception: feed = {}

    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if tier == "weekly":
        cot = fetch_cot()
        cot.update(fetch_gold_cot())   # adds {"XAU": [...]} from the COMEX disaggregated report
        feed["cot"] = cot
        feed["cot_updated"] = now
    if tier in ("weekly", "daily"):
        feed["retail"] = fetch_retail()
        feed["calendar"] = fetch_calendar()
        feed["daily_updated"] = now
    # 6h always refreshes price + recomputes signals
    feed["prices"] = fetch_prices()
    feed["price_updated"] = now

    cot_by_code = feed.get("cot", {})
    retail = feed.get("retail", fetch_retail())
    prices = feed["prices"]
    feed["signals"] = [evaluate(p, prices[p], retail[p], cot_by_code) for p in WATCH]
    feed["nfp"] = score_nfp(feed.get("calendar", fetch_calendar()), feed["signals"])
    feed["tier_last_run"] = {**feed.get("tier_last_run", {}), tier: now}

    OUT.write_text(json.dumps(feed, indent=2))
    print(f"[{tier}] feed.json written — {len(feed['signals'])} signals @ {now}")
    for s in feed["signals"]:
        print(f"  {s['pair']:8} {s['verdict']:6} conf {s['confidence']:>2}%  "
              f"retail {s['retail_long']}%L  COTnet {s['cot_net']}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--tier", choices=["6h", "daily", "weekly"], default="6h")
    run(ap.parse_args().tier)
