import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from decouple import config
import uvicorn
import asyncio

from core.signals import router as signals_router
from core.trade import router as trade_router
from core.webhook import router as webhook_router
from database.db import init_db
# TwelveData free plan = 8 requests/min: rate-limit + cache every call at the HTTP layer
from services import td_limiter as _td_limiter

import logging as _log
import re as _re


class _RedactTokens(_log.Filter):
    """Access logs print full URLs — never let ?token= / api keys reach the log."""
    _pat = _re.compile(r"((?:token|api_key|apikey|key)=)[^&\s\"]+", _re.I)

    def filter(self, record):
        if record.args:
            record.args = tuple(self._pat.sub(r"\1***", a) if isinstance(a, str) else a
                                for a in record.args)
        if isinstance(record.msg, str):
            record.msg = self._pat.sub(r"\1***", record.msg)
        return True


for _name in ("uvicorn.access", "uvicorn.error"):
    _log.getLogger(_name).addFilter(_RedactTokens())
_td_limiter.install()
from services import group_router as _group_router
_group_router.install()                       # copies channel posts to the configured groups / topics
# every Telegram post is also stored for the members' web feed
from services import signal_feed as _signal_feed
_signal_feed.install()

# The Telegram INBOUND bot (command webhook) pulls python-telegram-bot →
# cryptography. That is an OPTIONAL integration: outbound alerts go out over plain
# httpx (services.*._tg), so a broken/absent telegram lib must NOT take down the
# whole trading API. Import it defensively and degrade to a no-op if it fails.
try:
    from routes.telegram_routes import router as telegram_router
    from routes.telegram_routes import bot_startup as _bot_startup
    from routes.telegram_routes import bot_shutdown as _bot_shutdown
    _TELEGRAM_BOT_OK = True
except BaseException as _tg_err:  # ImportError, OR a cryptography rust
                                  # PanicException (which subclasses BaseException,
                                  # not Exception) — so BaseException is required.
    if isinstance(_tg_err, (KeyboardInterrupt, SystemExit)):
        raise
    import logging as _logging
    _logging.getLogger("uvicorn.error").warning(
        "Telegram inbound bot disabled (%s: %s) — outbound alerts still work",
        type(_tg_err).__name__, _tg_err)
    telegram_router = None
    _TELEGRAM_BOT_OK = False

    async def _bot_startup():      # no-op fallbacks
        return None

    async def _bot_shutdown():
        return None

from routes.admin import router as admin_router
from routes.market import router as market_router
from routes.alert_webhook import router as alert_webhook
from routes.history import router as history_router
# Also a Telegram-command module (imports python-telegram-bot); its router carries
# no HTTP endpoints, so degrade to None if the telegram lib is unavailable.
try:
    from routes.history_commands import router as history_cmd_router
except BaseException as _hc_err:
    if isinstance(_hc_err, (KeyboardInterrupt, SystemExit)):
        raise
    history_cmd_router = None
from routes.usdjpy import router as usdjpy_router
from routes.portfolio import router as portfolio_router
from routes.wildchance import router as wildchance_router
from routes.alerts import router as alerts_router
from routes.cbdr import router as cbdr_router
from routes.pdarrays import router as pdarrays_router
from routes.instruments import router as instruments_router
from routes.correlation import router as correlation_router
from routes.mirofish import router as mirofish_router
from routes.scorecard import router as scorecard_router
from routes.intraday import router as intraday_router
from routes.candlerange import router as candlerange_router
from routes.quarterly import router as quarterly_router
from routes.benner import router as benner_router
from routes.propfirm import router as propfirm_router
from routes.setups import router as setups_router
from routes.emit import router as emit_router
from routes.commodities import router as commodities_router
from routes.flow import router as flow_router
from routes.autoalert import router as autoalert_router
from routes.mmm import router as mmm_router
from routes.calendar import router as calendar_router
from routes.edgefinder import router as edgefinder_router
from routes.backtest import router as backtest_router
from routes.gold import router as gold_router
from routes.execution import router as execution_router
from routes.saas import router as saas_router
from routes.vaultum import router as vaultum_router
# Complementary intermarket/structure engines (best-of the parallel stream). The AMD
# triad route is intentionally NOT mounted — Bumblebee supersedes it.
from routes.pairs import router as pairs_router
from routes.structure import router as structure_router
# WildChance v4: 4-step pipeline audit + lunar overlay (prop challenge routes live in routes.propfirm)
from routes.pipeline import router as pipeline_router
from routes.lunar import router as lunar_router
from routes.swing import router as swing_router
from routes.bridge import router as bridge_router
from routes.sentiment import router as sentiment_router
from routes.derivs import router as derivs_router
from routes.cron import router as cron_router
from routes.zconfluence import router as zconfluence_router
from routes.yearly import router as yearly_router
from routes.sniper import router as sniper_router
from routes.stocks import router as stocks_router
from routes.flash import router as flash_router
from routes.data import router as data_router
from routes.tp_study_route import router as tp_study_router
from routes.sweep import router as sweep_router
from routes.journal import router as journal_router
from routes.ops_check import router as ops_router
from routes.signals_track import router as signals_track_router
from routes.fx import router as fx_router
from routes.research import router as research_router
from routes.terminal import router as terminal_router
from routes.member_terminal import router as member_terminal_router
from routes.copy import router as copy_router
from routes.edge2 import router as edge2_router
from routes.macro import router as macro_router
from routes.billing import router as billing_router
from routes.members import router as members_router
from routes.bt_engines import router as bt_engines_router   # Bumblebee / Warthog backtests

# Real-time streaming
from services.polygon_stream import polygon_stream
from services.usdjpy_scheduler import start_scanner
from services.wildchance_scheduler import start_wildchance_scheduler


from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup/shutdown via the modern lifespan context (on_event is deprecated and
    will be removed — this keeps DB-init + schedulers working across fastapi bumps)."""
    # --- startup ---
    import logging as _log
    _lg = _log.getLogger("uvicorn.error")
    try:                                   # worker threads schedule async work on this loop
        import asyncio as _aio
        from wildchance import wildchance_scraper as _wcs
        _wcs.MAIN_LOOP = _aio.get_running_loop()
    except Exception:
        pass
    # A DOWN/expired database must NOT crash-loop the whole API. The signal engines
    # (Optimus, VAULTUM, Bumblebee, Venom, …) are stateless compute — they stay live
    # even with no DB; only tracking/execution/SaaS endpoints need it (they 500 per-call
    # until DATABASE_URL is reachable). /health reports db_reachable so you see it.
    try:
        await init_db()
    except Exception as e:
        _lg.error("init_db failed (%s: %s) — API stays UP; DB-backed endpoints will "
                  "error until the database is reachable. Check DATABASE_URL.",
                  type(e).__name__, e)
    for _name, _start in (("usdjpy_scanner", start_scanner),
                          ("wildchance_scheduler", start_wildchance_scheduler)):
        try:
            _start()
        except Exception as e:
            _lg.warning("%s not started (%s) — core API unaffected", _name, e)
    async def _calendar_boot():
        from services import econ_calendar as _ec
        await _ec.ensure_loaded()            # stored calendar → blackouts work right after a restart
        if not _ec._events:
            await _ec.refresh()
    try:
        asyncio.create_task(_calendar_boot())
    except Exception as e:
        _lg.warning("calendar not loaded (%s)", e)
    try:
        asyncio.create_task(polygon_stream.start())   # real-time Polygon.io + Redis
    except Exception as e:
        _lg.warning("polygon stream not started (%s) — core API unaffected", e)
    if _TELEGRAM_BOT_OK:
        try:
            await _bot_startup()       # register the Telegram webhook (optional)
        except Exception as e:
            import logging
            logging.getLogger("uvicorn.error").warning("bot_startup skipped: %s", e)
    try:                                   # BTC Level-3 order flow (Bitstamp public feed)
        from services import orderflow_l3
        orderflow_l3.start()
    except Exception as e:
        _lg.warning("L3 order flow not started (%s)", e)
    yield
    # --- shutdown ---
    try:
        from services import orderflow_l3
        await orderflow_l3.stop()
    except Exception:
        pass
    if _TELEGRAM_BOT_OK:
        try:
            await _bot_shutdown()
        except Exception:
            pass


app = FastAPI(
    title="Wildchance Trading Bot API",
    description="Trading Bot Dashboard and API",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS Configuration
_origins = config("ALLOWED_ORIGINS", default="*")
ALLOWED_ORIGINS = [o.strip() for o in _origins.split(",") if o.strip()]
_allow_credentials = ALLOWED_ORIGINS != ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=_allow_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
)

# SaaS tier-gating — OPT-IN (SAAS_GATING_ENABLED=false by default). No-op unless
# turned on, so the current system + crons run unchanged.
try:
    from saas.gating import TierGatingMiddleware
    app.add_middleware(TierGatingMiddleware)
except Exception as _saas_err:
    import logging as _lg
    _lg.getLogger("uvicorn.error").warning("SaaS gating not loaded: %s", _saas_err)

from fastapi.responses import FileResponse as _FileResponse
from fastapi.responses import JSONResponse as _JSONResponse


@app.middleware("http")
async def _access_gate(request, call_next):
    """Operator-only unless public (services/access.py)."""
    from services.access import allowed
    if not allowed(request.url.path, request.headers, request.query_params):
        return _JSONResponse({"detail": "operator token required (X-Ops-Token or ?token=)"},
                             status_code=401)
    return await call_next(request)


def _scheduled(request) -> bool:
    """A call made by the in-app scheduler (/cron/tick) — carries the internal token."""
    import hmac
    from services.access import INTERNAL_TOKEN
    return hmac.compare_digest(str(request.headers.get("x-internal-token") or ""), INTERNAL_TOKEN)


@app.middleware("http")
async def _error_meter(request, call_next):
    """Every crash (500) and every slow request is counted (services/errors.py)."""
    import time as _t
    from services import errors as _err
    t0 = _t.time()
    try:
        resp = await call_next(request)
    except Exception as e:
        _err.record("http_500", f"{request.method} {request.url.path}", f"{type(e).__name__}: {e}")
        raise
    secs = _t.time() - t0
    if resp.status_code >= 500:
        kind = "upstream_data" if resp.status_code in (502, 503, 504) else "http_500"   # 502 = feed had no data
        _err.record(kind, f"{request.method} {request.url.path}", f"HTTP {resp.status_code}", secs * 1000)
    elif secs > _err.SLOW_REQUEST_S and not request.url.path.startswith(("/cron/", "/ops/checklist")) \
            and not _scheduled(request):                  # scheduler batch jobs: cron_slow (> 120 s) covers them
        _err.record("slow_request", f"{request.method} {request.url.path}", f"{secs:.0f} s", secs * 1000)
    return resp


@app.api_route("/", include_in_schema=False, methods=["GET", "HEAD"])
async def home():
    """Public landing page (members website). API status moved to /status."""
    return _FileResponse("static/site/index.html")


@app.api_route("/pricing", include_in_schema=False, methods=["GET", "HEAD"])
async def pricing_page():
    return _FileResponse("static/site/pricing.html")


@app.api_route("/members", include_in_schema=False, methods=["GET", "HEAD"])
async def members_page():
    return _FileResponse("static/site/members.html")


@app.api_route("/status", methods=["GET", "HEAD"])
async def status_json():
    return {"message": "Wildchance API is live 🚀", "status": "Server running"}


@app.api_route("/health", methods=["GET", "HEAD"])
async def health_check():
    """Deep health check — proves the app is actually WIRED, not just 'up'.

    Returns the mounted-route count (a 7-route app = include_router silently
    dropped every router, the boot bug), DB reachability, and the telegram bot
    state. A monitor pinging this catches an 'up but empty' deploy immediately."""
    route_paths = [r.path for r in app.routes if hasattr(r, "path")]
    routes_total = len(route_paths)
    gold_routes = len([p for p in route_paths if p.startswith("/gold")])
    # Healthy only if the real router surface mounted (built-ins alone are ~7).
    wired = routes_total > 100

    db_ok = None
    db_backend = None
    try:
        from database.db import engine
        from sqlalchemy import text
        db_backend = engine.dialect.name             # "postgresql" | "sqlite"
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False
    warnings = []
    if db_backend == "sqlite":
        warnings.append("DATABASE_URL missing/invalid → local SQLite: data is WIPED on every "
                        "deploy/restart. Set DATABASE_URL to Neon (docs/NEON_SETUP.md).")
    if not config("TWELVEDATA_API_KEY", default=None):
        warnings.append("TWELVEDATA_API_KEY not set — only the EA broker feed can supply bars.")

    try:
        from services.freshness import gold_status
        data = await gold_status()
    except Exception as e:
        data = {"status": "UNKNOWN", "error": str(e)[:120]}
    if data.get("status") == "STALE":
        warnings.append(f"Gold prices are STALE ({data.get('age_min')} min old) while the market "
                        "is open — signals are blind. Check the EA feed / TwelveData.")
    # NB: still HTTP 200 — a non-200 here could make Render restart the service on a
    # data outage. Monitors (GitHub backup run) read "status" instead.
    healthy = wired and (db_ok is not False) and data.get("status") != "STALE"
    return {
        "status": "healthy" if healthy else "degraded",
        "wired": wired,
        "routes_total": routes_total,
        "gold_routes": gold_routes,
        "db_reachable": db_ok,
        "db_backend": db_backend,
        "twelvedata_key_set": bool(config("TWELVEDATA_API_KEY", default=None)),
        "warnings": warnings,
        "data": data,
        "twelvedata": _td_limiter.status(),
        "telegram_bot": "enabled" if _TELEGRAM_BOT_OK else "disabled",
        "execution_mode": ("LIVE" if config("EXECUTION_ENABLED", default=False, cast=bool)
                           else "PAPER"),
    }


# Include all routers
app.include_router(alert_webhook)
app.include_router(signals_router)
app.include_router(trade_router)
app.include_router(webhook_router)
if telegram_router is not None:
    app.include_router(telegram_router)
app.include_router(admin_router)
app.include_router(market_router)
app.include_router(history_router)
if history_cmd_router is not None:
    app.include_router(history_cmd_router)
app.include_router(usdjpy_router)
app.include_router(portfolio_router)
app.include_router(wildchance_router)
app.include_router(alerts_router)
app.include_router(cbdr_router)
app.include_router(pdarrays_router)
app.include_router(instruments_router)
app.include_router(mirofish_router)
app.include_router(scorecard_router)
app.include_router(intraday_router)
app.include_router(candlerange_router)
app.include_router(quarterly_router)
app.include_router(benner_router)
app.include_router(propfirm_router)
app.include_router(setups_router)
app.include_router(emit_router)
app.include_router(commodities_router)
app.include_router(flow_router)
app.include_router(autoalert_router)
app.include_router(mmm_router)
app.include_router(calendar_router)
app.include_router(edgefinder_router)
app.include_router(backtest_router)
app.include_router(gold_router)
app.include_router(execution_router)
app.include_router(saas_router)
app.include_router(vaultum_router)
app.include_router(pairs_router)
app.include_router(structure_router)
app.include_router(pipeline_router)
app.include_router(lunar_router)
app.include_router(swing_router)
app.include_router(bridge_router)
app.include_router(sentiment_router)
app.include_router(derivs_router)
app.include_router(cron_router)
app.include_router(bt_engines_router)
app.include_router(zconfluence_router)
app.include_router(yearly_router)
app.include_router(sniper_router)
app.include_router(stocks_router)
app.include_router(flash_router)
app.include_router(data_router)
app.include_router(tp_study_router)
app.include_router(sweep_router)
app.include_router(journal_router)
app.include_router(ops_router)
app.include_router(signals_track_router)
app.include_router(fx_router)
app.include_router(research_router)
app.include_router(terminal_router)
app.include_router(member_terminal_router)
app.include_router(copy_router)
app.include_router(edge2_router)
app.include_router(macro_router)
app.include_router(billing_router)
app.include_router(members_router)
app.include_router(correlation_router)
from routes.signal_lab import router as signal_lab_router  # noqa: E402
app.include_router(signal_lab_router)
from routes.thesis import router as thesis_router  # noqa: E402
app.include_router(thesis_router)
from routes.elliott import router as elliott_router  # noqa: E402
app.include_router(elliott_router)

# Serve the static dashboards (EdgeFinder board at /static/dashboard/edgefinder.html).
# Guarded so a missing directory never blocks boot.
if os.path.isdir("static"):
    app.mount("/static", StaticFiles(directory="static"), name="static")


if __name__ == "__main__":
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8000,
        reload=True
    )
