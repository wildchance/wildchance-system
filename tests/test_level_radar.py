import asyncio

from services import level_radar as lr

WALLS = [{"label": "Upper inventory ceiling (call wall)", "price": 3800.0, "key": "inventory_ceiling"},
         {"label": "Primary hedge floor (put wall)", "price": 3600.0, "key": "primary_floor"},
         {"label": "Closest strike", "price": 3650.0, "key": "closest_strike"},
         {"label": "Max pain (expiry magnet)", "price": 3700.0, "key": "max_pain"}]
ZONES = [{"id": "XAU/USD:cluster:3500", "kind": "cluster", "label": "2026 -0.5", "low": 3495, "high": 3505}]


def _levels():
    return lr.merge("XAU/USD", WALLS, "2026-11-27", ZONES, 2.0)


def test_merge_keeps_walls_and_zones_drops_plain_strikes():
    lv = _levels()
    assert [x["kind"] for x in lv] == ["ceiling", "floor", "pivot", "cluster"]
    assert lv[0]["id"] == "XAU/USD:wall:inventory_ceiling:2026-11-27"


def test_fresh_tapped_broken():
    st = {}
    lv = lr.update(_levels(), [{"t": "1", "high": 3690, "low": 3660, "close": 3680}], st, 0)
    assert all(x["status"] == "fresh" for x in lv)
    lv = lr.update(_levels(), [{"t": "2", "high": 3801, "low": 3780, "close": 3795}], st, 0)      # into the ceiling
    ceil = next(x for x in lv if x["kind"] == "ceiling")
    assert ceil["status"] == "tapped" and ceil["taps"] == 1
    lv = lr.update(_levels(), [{"t": "3", "high": 3790, "low": 3760, "close": 3770},
                               {"t": "4", "high": 3830, "low": 3790, "close": 3825}], st, 0)       # closes above it
    assert next(x for x in lv if x["kind"] == "ceiling")["status"] == "broken"
    assert next(x for x in lv if x["kind"] == "floor")["status"] == "fresh"


def test_approach_alerts_once_and_only_fresh():
    st = {}
    lv = lr.update(_levels(), [{"t": "1", "high": 3640, "low": 3625, "close": 3630}], st, 0)
    hits = lr.approaching(lv, 3630, 80.0, st)                     # put wall 3600±2 is 0.35 ATR below
    assert [h["kind"] for h in hits] == ["floor"] and hits[0]["dist_atr"] == 0.35
    assert lr.approaching(lv, 3630, 80.0, st) == []               # once
    nf = lr.nearest_fresh(lv, 3630)
    assert nf["below"]["kind"] == "floor" and nf["above"]["kind"] == "pivot"


def test_wall_diff_on_new_bulletin():
    new = [{"label": "Upper inventory ceiling (call wall)", "price": 3850.0, "key": "inventory_ceiling"},
           {"label": "Dealer absorption shelf", "price": 3550.0, "key": "absorption_shelf"}]
    d = lr.wall_diff(WALLS, new)
    assert d["new"] == ["Dealer absorption shelf 3550"] and len(d["gone"]) == 3
    assert d["moved"] == ["Upper inventory ceiling (call wall) 3800 → 3850"]


def test_first_scan_learns_without_alerts(monkeypatch):
    sent = []

    async def bars(symbol, since):
        return [{"t": "2026-11-30T10:00:00", "high": 3640, "low": 3625, "close": 3630}]

    async def opt(symbol, live):
        return {"ok": True, "asof": "2026-11-27", "levels": WALLS}

    async def send(symbol, price, events):
        sent.append(events)
    from services import options_levels, yearly_cbdr
    monkeypatch.setattr(lr, "_bars_since", bars)
    monkeypatch.setattr(lr, "_send", send)
    monkeypatch.setattr(options_levels, "run", opt)

    async def yrun(s):
        return {"ok": False}
    monkeypatch.setattr(yearly_cbdr, "run", yrun)
    monkeypatch.setattr(yearly_cbdr, "cached_daily", lambda s: [(None, 1, 3700, 3600, 3650)] * 20)
    monkeypatch.setattr(lr, "_hourly_atr", lambda b, s: 100.0)
    state = {}
    loop = asyncio.new_event_loop()
    try:
        r1 = loop.run_until_complete(lr.scan("XAU/USD", state, True))
        assert r1["events"] == [] and not sent                     # warm-up
        state["_sym"]["XAU/USD"]["last_t"] = "2026-11-30T09:00:00"
        for k in list(state):
            if k != "_sym":
                state[k].pop("approach_alerted", None)
        r2 = loop.run_until_complete(lr.scan("XAU/USD", state, True))
    finally:
        loop.close()
    assert any("approaching FRESH" in e for e in r2["events"]) and sent


def test_non_yearly_market_never_fetches_yearly_history(monkeypatch):
    from services import options_levels, yearly_cbdr

    async def bars(symbol, since):
        return [{"t": f"2026-11-30T{h:02d}:00:00", "high": 1.10 + h / 1e4, "low": 1.09, "close": 1.095} for h in range(20)]

    async def opt(symbol, live):
        return {"ok": True, "asof": "2026-11-27", "levels": []}

    async def boom(s):
        raise AssertionError("yearly run (TwelveData) must not be called for EUR/AUD")
    monkeypatch.setattr(lr, "_bars_since", bars)
    monkeypatch.setattr(options_levels, "run", opt)
    monkeypatch.setattr(yearly_cbdr, "run", boom)
    loop = asyncio.new_event_loop()
    try:
        r = loop.run_until_complete(lr.scan("EUR/AUD", {}, False))
    finally:
        loop.close()
    assert r["atr"] and r["atr"] > 0                           # ATR from the hourly candles instead


def test_owner_key_levels_break_from_the_side_first_seen():
    keys = [{"label": "Sep 2025 60-day high", "price": 3641.06}, {"label": "40-day high", "price": 3430.26}]
    lv = lr.merge("XAU/USD", [], None, [], 2.0, keys)
    assert [x["source"] for x in lv] == ["owner", "owner"] and lv[0]["kind"] == "level"
    st = {}
    out = lr.update(lv, [{"t": "1", "high": 3600, "low": 3560, "close": 3580}], st, 0)       # both below/above set
    assert st["XAU/USD:key:3641.06"]["side"] == "ceiling" and st["XAU/USD:key:3430.26"]["side"] == "floor"
    out = lr.update(lv, [{"t": "2", "high": 3660, "low": 3600, "close": 3655}], st, 0)       # closes above 3641
    assert next(x for x in out if x["price"] == 3641.06)["status"] == "broken"
    assert next(x for x in out if x["price"] == 3430.26)["status"] == "fresh"


def test_inside_is_a_tap_and_close_levels_alert_as_one_confluence():
    keys = [{"label": "Friday mean", "price": 3637.51}, {"label": "W1 OB gate", "price": 3650.0},
            {"label": "box -0.5", "price": 3685.69}, {"label": "ext 1.5", "price": 3696.94},
            {"label": "invalidation", "price": 3700.0}, {"label": "far", "price": 3900.0}]
    lv = lr.merge("XAU/USD", [], None, [], 2.0, keys)
    st = {}
    lv = lr.update(lv, [{"t": "1", "high": 3664, "low": 3655, "close": 3661.7}], st, 0)
    hits = lr.approaching(lv, 3661.7, 98.0, st)
    groups = lr.group_hits(hits, 98.0)
    assert [len(g) for g in groups] == [2, 3]                       # 3637/3650 below · 3686/3697/3700 above
    line = lr.approach_line(groups[1])
    assert line.startswith("➡️ approaching FRESH confluence 3685.69–3700 (3 levels")
    inside = lr.merge("USD/JPY", [], None, [{"id": "USD/JPY:cluster:159.6", "kind": "cluster", "label": "c",
                                             "low": 159.57, "high": 159.99}], 0.0)
    st2 = {}
    inside = lr.update(inside, [], st2, 0)
    assert lr.approaching(inside, 159.71, 0.9, st2) == [] and st2["USD/JPY:cluster:159.6"]["status"] == "tapped"


def test_morning_check_names_the_missing_sync_key(monkeypatch):
    from routes import bridge
    from services import morning_check as mc
    monkeypatch.setattr(bridge, "REJECTED", {"n": 0, "last": None, "missing": 0})
    assert mc._rejected() is None
    monkeypatch.setattr(bridge, "REJECTED", {"n": 42, "last": "2026-11-30T07:00:00+00:00", "missing": 42})
    assert "42 pushes were refused" in mc._rejected() and "no sync key sent" in mc._rejected()
