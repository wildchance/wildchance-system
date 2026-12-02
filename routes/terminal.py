"""WildChance TERMINAL — one private screen with everything (owner / ops token).

  GET /terminal?token=…        the page (dark, auto-refresh 60 s, phone friendly)
  GET /terminal/data?token=…   one JSON with every tile (cached reads — no paid calls)
  GET /terminal/walls          dealer walls on candlesticks — one small chart per market
  GET /terminal/walls/data     candles (EA broker bars → free pool, never TwelveData) + walls
  GET /terminal/walls/detail   one market, ~400 bars + all walls, for the big chart
  GET /terminal/yearly         yearly CBDR on higher-timeframe candles: boxes, ladder, zones, plan
  GET /terminal/yearly/data    the cached yearly analysis + its daily bars (no extra fetch) + zone touches
"""

import asyncio
import datetime as dt
import os
import time
from typing import Optional

from fastapi import APIRouter, Body
from fastapi.responses import HTMLResponse

router = APIRouter(prefix="/terminal", tags=["terminal"])
WATCH = ["EUR/USD", "GBP/USD", "USD/JPY", "USD/CHF", "USD/CAD", "AUD/USD", "XAU/USD", "GBP/JPY", "EUR/JPY"]
OPTION_SYMS = ["XAU/USD", "EUR/USD", "GBP/USD", "USD/JPY", "USD/CHF", "USD/CAD", "AUD/USD", "NZD/USD",
               "NAS100", "SPX500", "US30", "GBP/JPY", "EUR/JPY", "EUR/GBP", "EUR/AUD", "EUR/CHF"]
_PAGE = os.path.join(os.path.dirname(__file__), "..", "static", "terminal", "index.html")
_WALLS_PAGE = os.path.join(os.path.dirname(__file__), "..", "static", "terminal", "walls.html")
WALL_TFS = {"1h": 120, "4h": 120, "1day": 90}
_walls_cache: dict = {}


async def _safe(coro, default=None, timeout: float = 12):
    try:
        return await asyncio.wait_for(coro, timeout=timeout)
    except Exception:
        return default


@router.get("", response_class=HTMLResponse)
async def page():
    with open(_PAGE, encoding="utf-8") as f:
        return HTMLResponse(f.read())


_VIP_PAGE = os.path.join(os.path.dirname(__file__), "..", "static", "terminal", "vip.html")
VIP_TTL_S = 300
_vip_cache: dict = {}
TRACKERS = [  # owner's audit table (times in GMT+3, the owner's clock)
    {"name": "COT watch (10 markets)", "when": "Saturday 04:15 GMT+3", "cmd": "/cot", "needs": "60 graded"},
    {"name": "COT focus bot (5 markets)", "when": "every 4 hours, weekdays", "cmd": "/focus", "needs": "60 graded, focus 5 only"},
    {"name": "Gold forward desk (4 sections)", "when": ":08 and :38 New York time, weekdays", "cmd": "/goldfwd",
     "needs": "60 graded per strategy"},
    {"name": "Fed-policy line", "when": "on every FX yearly-zone card", "cmd": "/fed", "needs": "information only"},
    {"name": "Signal auditor", "when": "every 15 minutes", "cmd": "/audit", "needs": "—"},
    {"name": "Pre-FOMC brief", "when": "09:35 GMT+3 on Fed decision days", "cmd": "/fomc", "needs": "information only"},
    {"name": "Prediction markets (Kalshi + Polymarket)", "when": "every 2 hours (:17)", "cmd": "/odds",
     "needs": "information only (snapshots for a future test)"},
]


@router.get("/vip", response_class=HTMLResponse)
async def vip_page():
    with open(_VIP_PAGE, encoding="utf-8") as f:
        return HTMLResponse(f.read())


async def vip_data() -> dict:
    """Private VIP desk: signal ladders (council + under review), the shadow trackers and their scoreboards,
    the pre-FOMC brief and the morning checklist — one page for visual auditing until the Jan-2027 milestone."""
    hit = _vip_cache.get("v")
    if hit and time.time() - hit[0] < VIP_TTL_S:
        return hit[1]
    from services import cot_focus_bot, cot_watch, data_store, fomc_brief, gold_forward, signal_auditor, signal_tracker
    out: dict = {"as_of": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "trackers": TRACKERS}
    log, _ = await _safe(data_store.get("ladder_log"), (None, None)) or (None, None)
    out["ladders"] = list(reversed(list(log or [])))[:40]
    cw = await _safe(cot_watch.cached(), {}) or {}
    out["cot"] = {"summary": cw.get("summary"), "focus": cw.get("focus"), "others": cw.get("others"),
                  "markets": (cw.get("state") or {}).get("markets", []),
                  "open": [b for b in cw.get("book") or [] if b.get("status") == "open"],
                  "council": cot_focus_bot.scoreboard(cw.get("book") or [])}
    from services import morning_check as mc_

    async def _checks():                     # the checklist's status lines only (theses / range maps are slow)
        fs = [mc_._system(), mc_._ea(dt.datetime.now(dt.timezone.utc)), mc_._errors(),
              mc_._cme(dt.date.today()), mc_._spotter(), mc_._drift(), mc_._labels()]
        got = await asyncio.gather(*[_safe(f, None, 8) for f in fs])
        return [c for c in [got[0], got[1], mc_._td()] + list(got[2:]) if c]
    # side by side, each capped — one cold source must not push the page past the 20 s slow mark
    from services import prediction_markets as pm_
    g, fb, checks = await asyncio.gather(_safe(gold_forward.run(notify=False), {}, 12),   # a look: never claims
                                         _safe(fomc_brief.build(), {}, 12), _safe(_checks(), [], 12))
    odds, _ = await _safe(data_store.get(pm_.KEY_STATE), (None, None)) or (None, None)    # last scheduled scan
    odds = dict(odds or {})
    out["odds"] = {"text": odds.get("text") or "first scan at the next :17 UTC (every 2 h) — or /odds",
                   "fed": odds.get("fed"),
                   "as_of": dt.datetime.fromtimestamp(odds["t"], dt.timezone.utc).isoformat(timespec="minutes") if odds.get("t") else None}
    g, fb = g or {}, fb or {}
    out["gold"] = {k: g.get(k) for k in ("score_london", "score_yearly", "score_turtle")} | {
        "text": g.get("text"), "gs": g.get("gs")}
    out["fomc"] = {"text": fb.get("text"), "today": fb.get("fomc_today")}
    rows = await _safe(signal_tracker._load(), []) or []
    rows = [r for r in rows if r.get("id") != "audit-marker"]
    out["signals"] = {"headline": signal_auditor.headline(signal_tracker.summarise(rows)),
                      "open": [{k: r.get(k) for k in ("symbol", "side", "entry", "stop", "targets", "hits", "source")}
                               for r in rows if r.get("result") == "open"][-20:]}
    out["checklist"] = [{"icon": c[0], "name": c[1], "detail": c[2]} for c in checks or []]
    _vip_cache["v"] = (time.time(), out)
    return out


@router.get("/vip/data")
async def vip_json():
    return await vip_data()


_RATES_PAGE = os.path.join(os.path.dirname(__file__), "..", "static", "terminal", "rates.html")
RATES_TTL_S = 600
_rates_cache: dict = {}


@router.get("/rates", response_class=HTMLResponse)
async def rates_page():
    with open(_RATES_PAGE, encoding="utf-8") as f:
        return HTMLResponse(f.read())


async def rates_data() -> dict:
    hit = _rates_cache.get("v")
    if hit and time.time() - hit[0] < RATES_TTL_S:
        return hit[1]
    from services import cot_history, world_rates
    rows = await world_rates.table()
    perf = await _safe(world_rates.performance(), {}, 15) or {}
    v = world_rates.view(rows, perf=perf)
    try:
        v["cot"] = cot_history.board()
    except Exception:
        v["cot"] = []
    try:
        from services import cot_watch
        v["cot_watch"] = await cot_watch.cached()
    except Exception:
        v["cot_watch"] = {}
    _rates_cache["v"] = (time.time(), v)
    return v


@router.get("/rates/data")
async def rates_json():
    """World policy rates (carry vs the Fed, hikers / cutters, next decisions), EM country-ETF
    performance (free daily data) and the COT positioning board."""
    return await rates_data()


@router.post("/rates/import")
async def rates_import(text: str = Body(..., media_type="text/plain"), asof: Optional[str] = None):
    """Paste the whole world-rates table (country line + tab row per bank) to refresh it."""
    from services import world_rates
    out = await world_rates.import_text(text, asof)
    _rates_cache.clear()
    return out


@router.get("/walls", response_class=HTMLResponse)
async def walls_page():
    with open(_WALLS_PAGE, encoding="utf-8") as f:
        return HTMLResponse(f.read())


def _bars_from(payload) -> list:
    """TwelveData-shaped payload → [{t (unix), o, h, l, c}] oldest first."""
    out = []
    for v in (payload or {}).get("values") or []:
        try:
            t = dt.datetime.fromisoformat(str(v["datetime"])[:19])
            t = t.replace(tzinfo=dt.timezone.utc) if t.tzinfo is None else t
            out.append({"t": int(t.timestamp()), "o": float(v["open"]), "h": float(v["high"]),
                        "l": float(v["low"]), "c": float(v["close"])})
        except (KeyError, TypeError, ValueError):
            continue
    return sorted({b["t"]: b for b in out}.values(), key=lambda b: b["t"])


def wall_kind(label: str) -> str:
    lb = label.lower()
    return "ceiling" if ("ceiling" in lb or "hedge wall" in lb) else "floor" if ("floor" in lb or "shelf" in lb) else "pivot"


async def _wall_tile(symbol: str, tf: str, n: int = 0) -> dict:
    from services import broker_feed
    from services.price_pool import alt_values
    from services.options_levels import run as opt_run
    n = n or WALL_TFS[tf]
    src, bars = "broker", _bars_from(await _safe(broker_feed.td_values(symbol, tf, n), None))
    if len(bars) < 20:                                          # EA not pushing this market → free pool
        src, bars = "pool", _bars_from(await _safe(alt_values(symbol, tf, n), None))
    live = bars[-1]["c"] if bars else None
    o = await _safe(opt_run(symbol, live), {}) or {}
    levels = [{"label": x["label"], "price": x["price"], "kind": wall_kind(x["label"]), "key": x.get("key")}
              for x in o.get("levels", []) if any(w in x["label"] for w in ("ceiling", "hedge wall", "floor", "shelf", "pain"))]
    return {"symbol": symbol, "bars": bars[-n:], "bar_source": src if bars else None, "live": live,
            "walls": levels, "source": o.get("underlying"), "asof": o.get("asof"), "pc": o.get("put_call_ratio")}


async def walls_data(tf: str = "1h") -> dict:
    import time
    tf = tf if tf in WALL_TFS else "1h"
    hit = _walls_cache.get(tf)
    if hit and time.time() - hit[0] < 600:                     # 10 min — bars and walls change slowly
        return hit[1]
    tiles = await asyncio.gather(*(_wall_tile(s, tf) for s in OPTION_SYMS))
    out = {"tf": tf, "as_of": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "tiles": [t for t in tiles if t["bars"] or t["walls"]]}
    _walls_cache[tf] = (time.time(), out)
    return out


_YEARLY_PAGE = os.path.join(os.path.dirname(__file__), "..", "static", "terminal", "yearly.html")


@router.get("/yearly", response_class=HTMLResponse)
async def yearly_page():
    with open(_YEARLY_PAGE, encoding="utf-8") as f:
        return HTMLResponse(f.read())


def weekly_bars(daily: list) -> list:
    """Daily (date, o, h, l, c) → weekly candles {t, o, h, l, c} (Monday-keyed, UTC)."""
    out: dict = {}
    for d, o, h, lo, c in daily:
        wk = d - dt.timedelta(days=d.weekday())
        t = int(dt.datetime(wk.year, wk.month, wk.day, tzinfo=dt.timezone.utc).timestamp())
        x = out.get(t)
        if not x:
            out[t] = {"t": t, "o": o, "h": h, "l": lo, "c": c}
        else:
            x["h"], x["l"], x["c"] = max(x["h"], h), min(x["l"], lo), c
    return [out[k] for k in sorted(out)]


def _radar_status(radar: Optional[dict], zid: str) -> dict:
    hit = (radar or {}).get(zid)
    return {"status": hit.get("status"), "taps": hit.get("taps")} if hit else {}


def near_clusters(r: dict, n: int = 5) -> list:
    """The n clusters nearest price + golden ones (inside the OTE) within 10 % of price, max 8."""
    px = r.get("price") or 0
    cl = sorted(r.get("clusters") or [], key=lambda c: abs((c.get("mid") or 0) - px))
    keep = cl[:n] + [c for c in cl[n:] if c.get("in_ote") and px and abs((c.get("mid") or 0) / px - 1) <= 0.10]
    return sorted(keep[:8], key=lambda c: c.get("mid") or 0)


def yearly_tile(r: dict, daily: list, tf: str, touches: list, radar: Optional[dict] = None) -> dict:
    if tf == "1day":
        bars = [{"t": int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp()),
                 "o": o, "h": h, "l": lo, "c": c} for d, o, h, lo, c in daily[-320:]]
    else:
        bars = weekly_bars(daily[-262 * 3:])
    ctrl = next((y for y in r.get("years") or [] if y["year"] == r.get("control")), None)
    boxes = [{"year": y["year"], "low": y["box_low"], "high": y["box_high"], "mean": y.get("mean"),
              "start": int(dt.datetime(y["year"], 1, 1, tzinfo=dt.timezone.utc).timestamp()),
              "end": int(dt.datetime(y["year"] + 1, 12, 31, tzinfo=dt.timezone.utc).timestamp()),
              "position": y.get("position_dev"), "peak": y.get("peak")} for y in r.get("years") or []]
    p = r.get("plan") or {}
    return {"symbol": r["symbol"], "price": r.get("price"), "as_of": r.get("as_of"), "control": r.get("control"),
            "bars": bars, "boxes": boxes,
            "ladder": [{"k": k, "price": v} for k, v in ((ctrl or {}).get("levels") or {}).items()],
            "clusters": [{**{k: c.get(k) for k in ("low", "high", "mid", "members", "in_ote")},
                          **_radar_status(radar, f"{r['symbol']}:cluster:{(c['low'] + c['high']) / 2:.6g}")}
                         for c in near_clusters(r)],
            "ote": r.get("ote"), "magnet": r.get("magnet"), "forming": r.get("forming"),
            "plan": {k: p.get(k) for k in ("side", "status", "entry", "stop", "targets", "note", "zone")} if p else None,
            "touches": touches[-8:],
            "runner_odds": [x for x in (yc_runner(r["symbol"], y["year"], y.get("peak") or {})
                                        for y in (r.get("years") or [])[-2:]) if x],
            "history": {k: (r.get("history") or {}).get(k) for k in ("years", "span", "median_up", "median_down")}
            if r.get("history") else None}


def yc_runner(symbol: str, year: int, peak: dict):
    try:
        from services.yearly_cbdr import runner_line
        return runner_line(symbol, year, peak)
    except Exception:
        return None


YEARLY_TTL_S = 600
_yearly_cache: dict = {}


async def yearly_data(tf: str = "1week") -> dict:
    """Yearly CBDR desk. The per-market analyses run side by side and the page is cached 10 min — one after
    another they took > 20 s (slow_request GET /terminal/yearly/data)."""
    from routes.yearly import DEFAULT
    from services import yearly_cbdr as yc
    tf = "1day" if tf == "1day" else "1week"
    hit = _yearly_cache.get(tf)
    if hit and time.time() - hit[0] < YEARLY_TTL_S:
        return hit[1]
    try:
        from services import zone_watch
        touches = await zone_watch.recent()
    except Exception:
        touches = []
    tiles = []
    syms = [x.strip() for x in DEFAULT.split(",")]
    runs = await asyncio.gather(*[_safe(yc.run(s), {}, 15) for s in syms])
    for s, r in zip(syms, runs):
        r = r or {}
        daily = yc.cached_daily(s)
        radar = None
        try:
            from services import level_radar
            radar = await level_radar.status_of(s)
        except Exception:
            pass
        if r.get("ok") and daily:
            tiles.append(yearly_tile(r, daily, tf, [t for t in touches if t.get("symbol") == s], radar))
    out = {"tf": tf, "as_of": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "tiles": tiles}
    _yearly_cache[tf] = (time.time(), out)
    return out


@router.get("/yearly/data")
async def yearly_json(tf: str = "1week"):
    return await yearly_data(tf)


_detail_cache: dict = {}


@router.get("/walls/detail")
async def walls_detail(symbol: str, tf: str = "1h"):
    """One market for the big chart: ~400 bars + every wall (cached 5 min)."""
    import time
    tf = tf if tf in WALL_TFS else "1h"
    sym = next((x for x in OPTION_SYMS if x.replace("/", "") == symbol.upper().replace("/", "")), None)
    if not sym:
        return {"ok": False, "reason": f"{symbol} has no dealer walls"}
    key = f"{sym}:{tf}"
    hit = _detail_cache.get(key)
    if hit and time.time() - hit[0] < 300:
        return hit[1]
    out = {"ok": True, "tf": tf, **(await _wall_tile(sym, tf, 400))}
    try:                                                   # level radar: fresh / tapped / broken per wall
        from services import level_radar
        st = await level_radar.status_of(sym)
        for w in out["walls"]:
            hit = st.get(f"{sym}:wall:{w.get('key') or w['label']}:{out.get('asof')}")
            if hit:
                w.update(status=hit.get("status"), taps=hit.get("taps"))
    except Exception:
        pass
    _detail_cache[key] = (time.time(), out)
    return out


@router.get("/walls/data")
async def walls_json(tf: str = "1h"):
    return await walls_data(tf)


TICKER = OPTION_SYMS + ["EUR/NZD", "XAG/USD", "BTC/USD"]
TICKER_TTL_S = 30
_ticker_cache: dict = {}


async def _free_values(sym: str, interval: str, n: int):
    """EA bars, then the free pool — the ticker never spends TwelveData credits."""
    from services import broker_feed
    from services.price_pool import alt_values
    for f in (broker_feed.td_values, alt_values):
        try:
            d = await f(sym, interval, n)
        except Exception:
            d = None
        if d and d.get("values"):
            return sorted(d["values"], key=lambda v: str(v["datetime"]))
    return []


def _quote(sym: str, intraday, daily) -> dict:
    if not intraday:
        return {"symbol": sym, "price": None}
    last = float(intraday[-1]["close"])
    today = str(intraday[-1]["datetime"])[:10]
    prev = [float(v["close"]) for v in daily if str(v["datetime"])[:10] < today]
    ref = prev[-1] if prev else float(intraday[0]["open"])
    chg = last - ref
    from services.signal_tracker import _pips
    return {"symbol": sym, "price": last, "chg": round(chg, 6), "pct": round(100 * chg / ref, 2) if ref else None,
            "pips": round(_pips(sym, "BUY", ref, last), 1) if "/" in sym else None}


async def ticker_data() -> dict:
    hit = _ticker_cache.get("v")
    if hit and time.time() - hit[0] < TICKER_TTL_S:
        return hit[1]

    async def one(sym):
        intra, daily = await asyncio.gather(_safe(_free_values(sym, "15min", 2), [], 6),
                                            _safe(_free_values(sym, "1day", 3), [], 6))
        return _quote(sym, intra, daily)
    quotes = await asyncio.gather(*[one(s) for s in TICKER])
    out = {"as_of": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "quotes": [q for q in quotes if q.get("price") is not None]}
    _ticker_cache["v"] = (time.time(), out)
    return out


@router.get("/ticker")
async def ticker():
    """Wall-street strip: last price + change vs the previous daily close, every asset we follow."""
    return await ticker_data()


@router.get("/data")
async def data():
    return await build()


BUILD_TTL_S = 60
_build_cache: dict = {}
_build_lock: Optional[asyncio.Lock] = None


async def build() -> dict:
    """Desk snapshot, cached 60 s; one build at a time (a refresh storm never stacks slow builds)."""
    global _build_lock
    hit = _build_cache.get("v")
    if hit and time.time() - hit[0] < BUILD_TTL_S:
        return hit[1]
    if _build_lock is None:
        _build_lock = asyncio.Lock()
    async with _build_lock:
        hit = _build_cache.get("v")
        if hit and time.time() - hit[0] < BUILD_TTL_S:
            return hit[1]
        out = await _build()
        _build_cache["v"] = (time.time(), out)
        return out


async def _build() -> dict:
    from services import data_store, econ_calendar as ec, fx_rotation as fx, regime, signal_tracker as stk
    from services import backtest as bt
    from services.data_feeds import macro_cached
    from services.options_levels import run as opt_run
    # independent lookups side by side (one after another a cold start passed the 20 s slow mark)
    _, st, rot, rows = await asyncio.gather(_safe(ec.ensure_loaded(), None, 8), _safe(fx.strength(), {}, 10),
                                            _safe(fx.rotation(), {}, 10), _safe(stk._load(), [], 8))
    st, rot, rows = st or {}, rot or {}, rows or []
    open_rows = [r for r in rows if r["result"] == "open"]
    from services.ohlc_service import fetch_ohlc_raw

    async def _wall(s):
        bars = await _safe(fetch_ohlc_raw(s, "1h", 2), []) or []
        live = bars[-1]["close"] if bars else None              # map futures strikes onto live spot
        return s, live, await _safe(opt_run(s, live), {}) or {}

    # independent lookups run side by side (one after another they took > 20 s)
    reg_list, wall_list, bt_list = await asyncio.gather(
        asyncio.gather(*[_safe(regime.compute(s), {}) for s in WATCH]),
        asyncio.gather(*[_wall(s) for s in OPTION_SYMS]),
        asyncio.gather(*[_safe(bt.edge(eng, s), None) for eng in ("z", "asia") for s in WATCH]))
    regimes = dict(zip(WATCH, reg_list))
    walls = {}
    for s, live, o in wall_list:
        if o.get("ok"):
            walls[s] = {"source": o.get("underlying"), "asof": o.get("asof"), "pc": o.get("put_call_ratio"),
                        "live": live,
                        "levels": [{"label": x["label"], "price": x["price"]} for x in o.get("levels", [])
                                   if any(w in x["label"] for w in ("ceiling", "hedge wall", "floor", "shelf", "pain"))]}
    feed = None
    try:
        from services.wildchance_service import get_latest_feed
        feed = await _safe(get_latest_feed(), None)
    except Exception:
        pass
    positioning = sorted([{k: s.get(k) for k in ("pair", "verdict", "confidence", "retail_long", "cot_rank", "cot_agrees")}
                          for s in (feed or {}).get("signals") or []], key=lambda x: -(x.get("confidence") or 0))
    backtests = {}
    pairs = [(eng, s) for eng in ("z", "asia") for s in WATCH]
    for (eng, s), v in zip(pairs, bt_list):
        if v and v.get("ok"):
                backtests.setdefault(eng, []).append({k: v.get(k) for k in ("symbol", "trades", "win_rate_pct",
                                                                            "expectancy_r", "max_drawdown_r")}
                                                     | {"stable": (v.get("walk_forward") or {}).get("stable")})
    audit, _ = await _safe(data_store.get("data_audit_last"), (None, None)) or (None, None)
    from services import edge_v2
    eb = await _safe(edge_v2.cached(), None) or {}
    edge = {"rows": [{k: r.get(k) for k in ("symbol", "score", "raw", "bias", "technical", "sentiment", "macro", "carry")}
                     for r in eb.get("rows", [])],
            "surprise_index": eb.get("surprise_index"), "updated": eb.get("updated")}
    m = macro_cached()
    try:
        from services import live_trades
        live = await _safe(live_trades.view(), {}) or {}
    except Exception:
        live = {}
    from services import errors as _errs
    health = _errs.summary()
    return {"health": health, "as_of": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "macro": {"vix": m.get("vix"), "yields": m.get("us_yields")},
            "strength": st.get("strength"), "pairings": st.get("pairings"), "rotation": rot,
            "exposure": fx.net_exposure(open_rows), "exposure_cap": fx.EXPOSURE_MAX,
            "open_signals": [{k: r.get(k) for k in ("symbol", "side", "entry", "stop", "targets", "source", "hits",
                                                    "sent_at")} for r in open_rows][-20:],
            "signal_stats": stk.summarise(rows), "regimes": regimes, "walls": walls, "live_trades": live,
            "calendar": [{k: e.get(k) for k in ("time_utc", "ccy", "title", "forecast", "previous", "blocks")}
                         for e in ec.upcoming(3, high_only=True)][:12],
            "positioning": positioning, "backtests": backtests, "edge": edge,
            "audit": {"summary": (audit or {}).get("summary"), "as_of": (audit or {}).get("as_of"),
                      "issues": [i for i in (audit or {}).get("items", []) if i.get("status") != "✅"][:12]}}
