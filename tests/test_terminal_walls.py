import asyncio


def _run(coro):
    loop = asyncio.new_event_loop()          # private loop: never clears the global one other tests use
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()

from routes import terminal
from services import access


def test_walls_page_is_public_but_data_is_not(monkeypatch):
    monkeypatch.setattr(access, "ops_token", lambda: "secret")
    assert access.allowed("/terminal/walls", {}, {})
    assert not access.allowed("/terminal/walls/data", {}, {})


def test_wall_kind():
    assert terminal.wall_kind("call ceiling 4,003.7") == "ceiling" and terminal.wall_kind("hedge wall") == "ceiling"
    assert terminal.wall_kind("put floor") == "floor" and terminal.wall_kind("max pain") == "pivot"


def test_walls_data_uses_broker_then_pool_never_twelvedata(monkeypatch):
    from services import broker_feed, price_pool, options_levels, ohlc_service
    calls = []
    vals = {"values": [{"datetime": f"2026-11-30 {h:02d}:00:00", "open": 1, "high": 2, "low": 0.5, "close": 1.5}
                       for h in range(24)]}

    async def broker(symbol, interval, n, timezone="UTC"):
        calls.append(("broker", symbol))
        return vals if symbol == "XAU/USD" else None

    async def pool(symbol, interval, n, timezone="UTC"):
        calls.append(("pool", symbol))
        return vals

    async def opt(symbol, live):
        return {"ok": True, "underlying": "CME", "asof": "2026-11-27", "put_call_ratio": 1.2,
                "levels": [{"label": "call ceiling", "price": 2.5}, {"label": "put floor", "price": 0.4},
                           {"label": "strike 1.0", "price": 1.0}]}

    async def td(*a, **k):
        raise AssertionError("TwelveData must not be called")
    monkeypatch.setattr(broker_feed, "td_values", broker)
    monkeypatch.setattr(price_pool, "alt_values", pool)
    monkeypatch.setattr(options_levels, "run", opt)
    monkeypatch.setattr(ohlc_service, "fetch_ohlc_raw", td)
    terminal._walls_cache.clear()
    d = _run(terminal.walls_data("4h"))
    gold = next(t for t in d["tiles"] if t["symbol"] == "XAU/USD")
    assert gold["bar_source"] == "broker" and len(gold["bars"]) == 24 and gold["bars"][0]["t"] < gold["bars"][-1]["t"]
    assert [w["kind"] for w in gold["walls"]] == ["ceiling", "floor"]           # plain strikes dropped
    eur = next(t for t in d["tiles"] if t["symbol"] == "EUR/USD")
    assert eur["bar_source"] == "pool"
    assert _run(terminal.walls_data("4h")) is d                          # cached
    terminal._walls_cache.clear()


def test_walls_detail_one_market_more_bars(monkeypatch):
    seen = {}

    async def tile(symbol, tf, n=0):
        seen.update(symbol=symbol, tf=tf, n=n)
        return {"symbol": symbol, "bars": [{"t": 1, "o": 1, "h": 1, "l": 1, "c": 1}], "walls": [], "live": 1}
    monkeypatch.setattr(terminal, "_wall_tile", tile)
    terminal._detail_cache.clear()
    d = _run(terminal.walls_detail("xauusd", "4h"))
    assert d["ok"] and seen == {"symbol": "XAU/USD", "tf": "4h", "n": 400}
    assert not _run(terminal.walls_detail("DOGEUSD"))["ok"]
    terminal._detail_cache.clear()
