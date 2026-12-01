import asyncio

from routes import terminal


def test_quote_change_vs_previous_daily_close():
    intra = [{"datetime": "2026-12-01 14:45:00", "open": 1.0890, "close": 1.0892},
             {"datetime": "2026-12-01 15:00:00", "open": 1.0892, "close": 1.08935}]
    daily = [{"datetime": "2026-11-27", "close": 1.0870}, {"datetime": "2026-11-30", "close": 1.08850},
             {"datetime": "2026-12-01", "close": 1.08935}]
    q = terminal._quote("EUR/USD", intra, daily)
    assert q["price"] == 1.08935 and q["pips"] == 8.5 and q["pct"] == 0.08
    assert terminal._quote("EUR/USD", [], daily)["price"] is None


def test_ticker_uses_free_sources_only(monkeypatch):
    from services import broker_feed, price_pool
    seen = []

    async def ea(sym, interval, n, timezone="UTC"):
        seen.append(("ea", sym))
        return None

    async def pool(sym, interval, n, timezone="UTC"):
        seen.append(("pool", sym))
        return {"values": [{"datetime": "2026-12-01 15:00:00", "open": 1.0, "close": 1.01}]} if sym == "EUR/USD" else None
    monkeypatch.setattr(broker_feed, "td_values", ea)
    monkeypatch.setattr(price_pool, "alt_values", pool)
    monkeypatch.setattr(terminal, "_ticker_cache", {})
    loop = asyncio.new_event_loop()
    try:
        d = loop.run_until_complete(terminal.ticker_data())
    finally:
        loop.close()
    assert [q["symbol"] for q in d["quotes"]] == ["EUR/USD"]
    assert {k for k, _ in seen} == {"ea", "pool"}


def test_page_title_and_down_trend_red():
    html = open(terminal._PAGE, encoding="utf-8").read()
    assert "WILDCHANCE CONGLOMERATE WALL STREET" in html and 'id="strip"' in html
    assert 'r.trend === "DOWN" ? "down" : "up"' in html
