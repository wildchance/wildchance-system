import datetime as dt

from services import cot_focus_bot as fb
from services import cot_watch as cw


def _bars(q1_lo, q1_hi, last, oct_open=None, oct_close=None):
    out = []
    d = dt.date(2026, 1, 2)
    for i in range(70):
        p = q1_lo + (q1_hi - q1_lo) * (i % 10) / 9
        out.append((d + dt.timedelta(days=i), p, p + 0.001, p - 0.001, p))
    o, c = oct_open or q1_lo, oct_close or q1_hi
    for k in range(20):                                      # October = the quarter's first month
        p = o + (c - o) * k / 19
        out.append((dt.date(2026, 10, 1) + dt.timedelta(days=k), p, p + 0.002, p - 0.002, p))
    out.append((dt.date(2026, 11, 27), last, last + 0.002, last - 0.002, last))
    return out


def test_zones_in_pair_terms_incl_inverted():
    z = fb.zones("NZD", _bars(0.56, 0.60, 0.545), dt.date(2026, 12, 1))
    assert z["crowd_short"]["trade"] == "BUY NZD/USD" and z["crowd_short"]["edge"] == 0.56
    assert z["crowd_long"]["trade"] == "SELL NZD/USD" and z["crowd_long"]["edge"] == 0.60
    j = fb.zones("JPY", _bars(150.0, 160.0, 158.0), dt.date(2026, 12, 1))
    # crowd most-short yen → fade = long yen = SELL USD/JPY, needs USD/JPY above its yearly high
    assert j["crowd_short"]["trade"] == "SELL USD/JPY" and j["crowd_short"]["edge"] == 160.0


def test_primed_when_cot_near_extreme_and_price_in_zone():
    zs = fb.zones("NZD", _bars(0.56, 0.60, 0.545), dt.date(2026, 12, 1))
    a = fb.assess("NZD", 14.0, 0.545, zs, None)
    assert a["state"] == "primed" and a["crowd_short"]["price_in_zone"] and a["crowd_short"]["cot_points_away"] == 4.0
    assert "BUY NZD/USD" in a["notes"][0]
    at = fb.assess("NZD", 2.0, 0.545, zs, None)                 # already extreme: not primed (needs a reset)
    assert at["state"] == "at extreme + in zone" and not at["notes"]
    far = fb.assess("NZD", 50.0, 0.545, zs, None)
    assert far["state"] == "idle"


def test_open_trade_r_and_milestones_once():
    zs = fb.zones("NZD", _bars(0.56, 0.60, 0.545), dt.date(2026, 12, 1))
    tr = {"side": "BUY", "entry": 0.545, "stop": 0.535, "risk": 0.01, "exit_due": "2027-01-26", "entry_date": "2026-12-01"}
    a = fb.assess("NZD", 2.0, 0.566, zs, tr)
    assert a["state"] == "in trade" and a["trade"]["r_now"] == 2.1
    msgs = fb.milestones({}, a, dt.date(2026, 12, 20))
    assert any("+1R" in m for m in msgs) and any("+2R" in m for m in msgs)
    assert not [m for m in fb.milestones({"NZD": {"best_r": 2.1, "state": "in trade"}}, a, dt.date(2026, 12, 20)) if "R " in m]


def test_scoreboard_promotion_rule():
    few = [{"market": "XAG", "status": "closed", "r": 1.0}] * 10
    assert not fb.scoreboard(few)["council_ready"] and fb.scoreboard(few)["graded"] == 10
    rs = [2.0, -1.0, 1.5, -1.0, 0.8] * 12                     # 60 graded, mean +0.46R
    book = [{"market": "JPY", "status": "closed", "r": r} for r in rs] + [{"market": "EUR", "status": "closed", "r": -5}]
    sb = fb.scoreboard(book)
    assert sb["graded"] == 60 and sb["mean_r"] == 0.46 and sb["council_ready"]   # EUR (not focus) ignored
    assert set(cw.FOCUS) == {"JPY", "CL", "CAD", "NZD", "XAG"}


def test_live_only_stop_touch_is_graded_at_the_stop(monkeypatch):
    import asyncio
    from services import data_store, signal_tracker
    store = {cw.KEY_BOOK: [{"key": "NZD:x", "market": "NZD", "symbol": "NZD/USD", "side": "BUY", "entry": 0.545,
                            "stop": 0.535, "risk": 0.01, "status": "open", "entry_date": "2026-11-26",
                            "exit_due": "2027-01-21"}]}

    async def get(k):
        return store.get(k), None

    async def put(k, v):
        store[k] = v

    async def bars(sym):
        return _bars(0.56, 0.60, 0.540)                       # daily bars never reached 0.535

    async def live(sym):
        return 0.5340 if sym == "NZD/USD" else None           # …but the live price is through the stop

    async def cached():
        return {"state": {"markets": []}, "book": store[cw.KEY_BOOK]}

    async def hist(m):
        return []
    monkeypatch.setattr(data_store, "get", get)
    monkeypatch.setattr(data_store, "put", put)
    monkeypatch.setattr(cw, "_bars", bars)
    monkeypatch.setattr(cw, "cached", cached)
    monkeypatch.setattr(cw, "history", hist)
    monkeypatch.setattr(signal_tracker, "_last_price", live)
    loop = asyncio.new_event_loop()
    try:
        rep = loop.run_until_complete(fb.run(today=dt.date(2026, 12, 2)))
    finally:
        loop.close()
    g = store[cw.KEY_BOOK][0]
    assert g["status"] == "closed" and g["r"] == -1.0 and g["exit_how"].startswith("stopped")
    assert any("stopped" in n for n in rep["news"])
