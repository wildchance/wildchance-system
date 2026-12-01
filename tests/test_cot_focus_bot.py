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


def test_open_trade_r_tps_and_due_once():
    zs = fb.zones("NZD", _bars(0.56, 0.60, 0.545), dt.date(2026, 12, 1))
    tr = {"side": "BUY", "entry": 0.545, "stop": 0.535, "risk": 0.01, "exit_due": "2027-01-26", "entry_date": "2026-12-01",
          "tp_hits": [{"tp": 1}]}
    a = fb.assess("NZD", 2.0, 0.566, zs, tr)
    assert a["state"] == "in trade" and a["trade"]["r_now"] == 2.1
    assert a["trade"]["tps"] == [0.555, 0.565, 0.575] and a["trade"]["tp_hits"] == [1]
    assert fb.milestones({}, a, dt.date(2026, 12, 20)) == []
    due = fb.milestones({}, a, dt.date(2027, 1, 26))
    assert len(due) == 1 and "8 weeks up" in due[0]
    assert fb.milestones({"NZD": {"due": True}}, a, dt.date(2027, 1, 27)) == []


def test_tp_hits_stop_first_and_sell_side():
    b = {"side": "BUY", "entry": 1.0, "stop": 0.98, "risk": 0.02}
    d = dt.date(2026, 12, 1)
    path = [(d, 1.0, 1.025, 0.995, 1.02), (d + dt.timedelta(days=1), 1.02, 1.045, 1.01, 1.04),
            (d + dt.timedelta(days=2), 1.04, 1.07, 0.97, 1.0)]          # TP1, TP2, then a stop-touching day
    assert [h["tp"] for h in fb.tp_hits(b, path)] == [1, 2]            # TP3 that day does not count
    s = {"side": "SELL", "entry": 160.0, "stop": 161.0, "risk": 1.0}
    assert [h["tp"] for h in fb.tp_hits(s, [(d, 160, 160.5, 157.9, 158)])] == [1, 2]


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


def test_tp_cards_go_to_the_owner_once(monkeypatch):
    import asyncio
    from services import data_store, flash_card, signal_tracker
    store = {cw.KEY_BOOK: [{"key": "XAG:x", "market": "XAG", "symbol": "XAG/USD", "side": "BUY", "entry": 42.0,
                            "stop": 41.0, "risk": 1.0, "status": "open", "entry_date": "2026-12-01",
                            "exit_due": "2027-01-26"}]}
    sent = []

    async def get(k):
        return store.get(k), None

    async def put(k, v):
        store[k] = v

    async def bars(sym):
        b = _bars(60.0, 70.0, 42.0)
        return b + [(dt.date(2026, 12, 2), 42.0, 44.2, 41.8, 44.0)]      # TP1 43, TP2 44 hit; stop untouched

    async def live(sym):
        return None

    async def cached():
        return {"state": {"markets": []}, "book": store[cw.KEY_BOOK]}

    async def hist(m):
        return []

    async def card(sym, side, op, cl, note, when=None):
        sent.append((sym, cl, note))
        return {"sent": True}
    for mod, name, fn in ((data_store, "get", get), (data_store, "put", put), (cw, "_bars", bars),
                          (cw, "cached", cached), (cw, "history", hist), (signal_tracker, "_last_price", live),
                          (flash_card, "send_owner_card", card)):
        monkeypatch.setattr(mod, name, fn)
    from services import owner_notify

    async def send(t):
        return True
    monkeypatch.setattr(owner_notify, "send", send)
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(fb.run(notify=True, today=dt.date(2026, 12, 3)))
        loop.run_until_complete(fb.run(notify=True, today=dt.date(2026, 12, 3)))   # second run: no repeats
    finally:
        loop.close()
    assert [(s, c) for s, c, _ in sent] == [("XAG/USD", 43.0), ("XAG/USD", 44.0)]
    assert "TP1 (+1R)" in sent[0][2] and "shadow" in sent[0][2]
    assert [h["tp"] for h in store[cw.KEY_BOOK][0]["tp_hits"]] == [1, 2] and store[cw.KEY_BOOK][0]["status"] == "open"


def test_silver_pips_and_pip_value():
    from propfirm.target_lots import pip_size, pip_value_per_lot
    from services import flash_card
    assert pip_size("XAG/USD") == 0.01 and pip_value_per_lot("XAGUSD") == 50.0
    assert flash_card.pips("XAG/USD", "BUY", 42.918, 44.793) == 187.5
    assert flash_card.caption("XAG/USD", "BUY", 42.918, 44.793) == "✅ XAG/USD BUY +187.5 pips (42.918 → 44.793)"
    assert pip_size("XAU/USD") == 0.1 and pip_value_per_lot("XAU/USD") == 10.0          # gold unchanged
