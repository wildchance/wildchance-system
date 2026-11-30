import datetime as dt
import math

from services import yearly_cbdr as yc, zone_watch as zw
from routes import terminal

R = {"ok": True, "symbol": "XAU/USD", "price": 3668.5,
     "clusters": [{"low": 3600, "high": 3615, "mid": 3607.5, "members": ["2026 -0.5", "2025 +2"], "in_ote": True},
                  {"low": 3900, "high": 3910, "mid": 3905, "members": ["2024 +3"], "in_ote": False}],
     "ote": {"zone_bottom": 3500, "zone_top": 3560, "sweet": 3530, "leg": "bull"},
     "plan": {"side": "BUY", "status": "limit", "entry": 3621.2}, "magnet": {"year": 2025, "mean": 2877.2}}


T0 = 1_800_000_000


def test_zones_and_taps_need_an_outside_to_inside_move():
    zs = zw.zones(R)
    assert [z["kind"] for z in zs] == ["cluster", "cluster", "ote", "plan", "magnet"]
    state = {}
    first = zw.taps(zs, {"high": 3612, "low": 3605}, state, now=T0 + 1000)          # first look: just learn state
    assert first == []
    assert zw.taps(zs, {"high": 3650, "low": 3640}, state, now=T0 + 2000) == []      # outside everything
    hit = zw.taps(zs, {"high": 3625, "low": 3610}, state, now=T0 + 3000)             # back into cluster + plan
    assert {z["kind"] for z in hit} == {"cluster", "plan"}
    zw.taps(zs, {"high": 3650, "low": 3640}, state, now=T0 + 4000)
    again = zw.taps(zs, {"high": 3625, "low": 3610}, state, now=T0 + 5000)          # inside the 24 h cooldown
    assert again == []


def test_tap_card_carries_desk_view_and_says_context():
    z = zw.zones(R)[0]
    txt = zw.card("XAU/USD", z, {"t": "2026-11-30 14:00:00", "high": 3612, "low": 3605, "close": 3609},
                  {"t": "2026-11-30T12:20:00", "consensus": {"bias": "SELL", "buys": 0, "sells": 2},
                   "seats": {"researcher": {"risk": "DXY fails at 105"}}})
    assert "Zone tapped" in txt and "AI desk" in txt and "SELL" in txt and "not an entry" in txt


def test_far_plan_is_watched_not_a_limit():
    d0 = dt.date(2026, 6, 1)
    daily = [(d0 + dt.timedelta(i), 0, 0, 0, 100 * math.exp(0.01 * math.sin(i))) for i in range(80)]
    assert yc.too_far(99.0, daily) is None
    note = yc.too_far(70.0, daily)
    assert note and "watched as a zone, not a limit" in note


def test_yearly_tile_weekly_bars_and_cluster_trim():
    d0 = dt.date(2026, 1, 5)
    daily = [(d0 + dt.timedelta(i), 1, 2, 0.5, 1.5) for i in range(30)]
    w = terminal.weekly_bars(daily)
    assert len(w) == 5 and w[0]["t"] < w[1]["t"]
    many = {**R, "years": [], "clusters": [{"low": p, "high": p + 1, "mid": p + 0.5, "members": [], "in_ote": p in (1000, 3400)}
                                          for p in range(1000, 5000, 100)]}
    t = terminal.yearly_tile(many, daily, "1week", [])
    mids = [c["mid"] for c in t["clusters"]]
    assert len(t["clusters"]) == 6 and 3400.5 in mids and 1000.5 not in mids   # 5 nearest + golden within 10 %


def test_intraday_scan_uses_free_bars_before_twelvedata(monkeypatch):
    import asyncio
    from services import intraday_service as isv, broker_feed, price_pool
    vals = {"values": [{"datetime": f"2026-11-30 {h:02d}:00:00", "close": 1 + h / 100} for h in range(24)] * 3}

    async def broker(symbol, interval, n, timezone="UTC"):
        return None

    async def pool(symbol, interval, n, timezone="UTC"):
        return vals

    async def td(*a, **k):
        raise AssertionError("TwelveData must not be called when free bars exist")
    monkeypatch.setattr(broker_feed, "td_values", broker)
    monkeypatch.setattr(price_pool, "alt_values", pool)
    monkeypatch.setattr(isv, "instrument_closes", td)
    loop = asyncio.new_event_loop()
    try:
        closes, src = loop.run_until_complete(isv._closes(isv.get_instrument("EUR/USD"), "1h", 60))
    finally:
        loop.close()
    assert src == "pool" and closes[0] <= closes[-1]


def test_scheduler_calls_are_not_slow_request_alarms():
    import main
    from services.access import INTERNAL_TOKEN

    class Req:
        def __init__(self, h):
            self.headers = h
    assert main._scheduled(Req({"x-internal-token": INTERNAL_TOKEN}))
    assert not main._scheduled(Req({})) and not main._scheduled(Req({"x-internal-token": "nope"}))
