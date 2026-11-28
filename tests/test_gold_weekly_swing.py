import datetime as dt

from services import gold_weekly_swing as gw

NY = gw.NY


def _bar(day, hh, mm, o, h, l, c, v=1.0):
    t = dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=NY)
    return {"t": t, "open": o, "high": h, "low": l, "close": c, "volume": v}


def _day(day, path):
    """30-min bars from 00:00 NY following a list of closes."""
    out, prev = [], path[0]
    for i, c in enumerate(path):
        hh, mm = divmod(i * 30, 60)
        out.append(_bar(day, hh, mm, prev, max(prev, c) + 0.5, min(prev, c) - 0.5, c))
        prev = c
    return out


def test_monday_builds_the_map_and_never_trades():
    st = gw.new_state()
    mon = dt.date(2026, 12, 7)
    for b in _day(mon, [3600 + i for i in range(48)]):
        assert gw.step(st, b, 3600, atr=20, tr=1) == []
    assert st["box"] is not None and st["pos"] is None


def test_long_breakout_with_trend_then_vwap_exit_and_record():
    st = gw.new_state()
    mon, tue = dt.date(2026, 12, 7), dt.date(2026, 12, 8)
    for b in _day(mon, [3600] * 48):
        gw.step(st, b, 3600, 20, 1)
    ev = []
    for b in _day(tue, [3600, 3602, 3610]):          # top = 3600 + 0.4×20 = 3608 → long at 3610
        ev += gw.step(st, b, 3600, 20, 1)
    assert ev and ev[0]["type"] == "open" and ev[0]["side"] == 1 and ev[0]["entry"] == 3610
    ev = []
    for b in _day(tue, [3610] * 3 + [3590, 3589]):  # reuse times; two closes below the weekly VWAP
        b["t"] = b["t"] + dt.timedelta(hours=3)
        ev += gw.step(st, b, 3600, 20, 1)
    assert ev and ev[-1]["type"] == "close" and "VWAP" in ev[-1]["why"]
    rec = gw.record(st["closed"])
    assert rec["n"] == 1 and rec["avg_pct"] < 0


def test_counter_trend_breakouts_are_ignored_and_one_trade_per_side():
    st = gw.new_state()
    mon, tue = dt.date(2026, 12, 7), dt.date(2026, 12, 8)
    for b in _day(mon, [3600] * 48):
        gw.step(st, b, 3600, 20, -1)
    assert all(e["type"] != "open" for b in _day(tue, [3600, 3610, 3620]) for e in gw.step(st, b, 3600, 20, -1))
    st2 = gw.new_state()
    st2["used"] = [1]
    st2["week"] = gw.week_start(_bar(tue, 1, 0, 1, 1, 1, 1)["t"]).isoformat()
    assert gw.step(st2, _bar(tue, 2, 0, 3600, 3611, 3600, 3610), 3600, 20, 1) == []


def test_friday_close_and_week_roll():
    st = gw.new_state()
    mon, fri = dt.date(2026, 12, 7), dt.date(2026, 12, 11)
    for b in _day(mon, [3600] * 48):
        gw.step(st, b, 3600, 20, 1)
    st["pos"] = {"side": 1, "entry": 3600.0, "t": "x", "vwap": 3600, "top": 0, "bottom": 0, "box": None}
    ev = gw.step(st, _bar(fri, 15, 30, 3640, 3641, 3639, 3640), 3600, 20, 1)
    assert ev and ev[0]["why"] == "Friday close" and ev[0]["pnl_pct"] > 1
    st["pos"] = {"side": -1, "entry": 3600.0, "t": "x", "vwap": 3600, "top": 0, "bottom": 0, "box": None, "last": 3590}
    ev = gw.step(st, _bar(dt.date(2026, 12, 14), 0, 0, 3590, 3591, 3589, 3590), 3590, 20, 1)
    assert ev and ev[0]["why"] == "week rolled"


def test_trend_and_atr_helpers_and_text():
    assert gw.trend([100] * 40 + [100 + i for i in range(20)]) == 1
    assert gw.trend([1.0] * 30) == 0 and gw.atr14([1.0] * 13) is None
    assert "Gold weekly swing" in gw.text(gw.new_state())


def test_first_run_warms_up_silently(monkeypatch):
    import asyncio
    from services import data_store, signal_lab
    store = {}

    async def get(k):
        return store.get(k), None

    async def put(k, v):
        store[k] = v
    monkeypatch.setattr(data_store, "get", get)
    monkeypatch.setattr(data_store, "put", put)
    mon, tue = dt.date(2026, 12, 7), dt.date(2026, 12, 8)
    bars = _day(mon, [3600] * 48) + _day(tue, [3600, 3602, 3610] + [3590, 3589])

    async def b30(n=400):
        return bars

    async def daily(sym, n):
        return [{"d": f"2026-09-{i % 28 + 1:02d}" if i < 28 else f"2026-10-{i % 28 + 1:02d}" if i < 56 else
                 f"2026-11-{i % 28 + 1:02d}", "high": 3620.0, "low": 3600.0, "close": 3500.0 + i * 2} for i in range(70)]
    monkeypatch.setattr(gw, "_bars30", b30)
    monkeypatch.setattr(signal_lab, "_daily", daily)
    sent = []

    async def send(t):
        sent.append(t)
    import services.owner_notify as on
    monkeypatch.setattr(on, "send", send)
    r = asyncio.new_event_loop().run_until_complete(gw.run(notify=True))
    assert r["ok"] and r["events"] == [] and sent == [] and store[gw.KEY]["closed"] == []


def test_reentry_at_the_fib_pullback_exits_with_the_trade():
    st = gw.new_state()
    mon, tue = dt.date(2026, 12, 7), dt.date(2026, 12, 8)
    for b in _day(mon, [3600] * 48):
        gw.step(st, b, 3600, 20, 1)
    st["pos"] = {"side": 1, "entry": 3600.0, "t": "x", "vwap": 3550, "top": 0, "bottom": 0, "box": None}
    ev = gw.step(st, _bar(tue, 9, 0, 3600, 3640, 3600, 3638), 3600, 20, 1)        # move +40 ≥ 0.5×ATR
    assert ev == []
    ev = gw.step(st, _bar(tue, 9, 30, 3638, 3639, 3617, 3620), 3600, 20, 1)       # pullback into 50–61.8 %
    assert ev and ev[0]["type"] == "add" and ev[0]["price"] == 3620.0 and ev[0]["zone"] == [3615.28, 3620.0]
    assert gw.step(st, _bar(tue, 10, 0, 3620, 3622, 3616, 3618), 3600, 20, 1) == []   # one add per trade
    fri = dt.date(2026, 12, 11)
    close = gw.step(st, _bar(fri, 15, 30, 3660, 3661, 3659, 3660), 3600, 20, 1)
    assert close[0]["add"]["price"] == 3620.0 and close[0]["add"]["pnl_pct"] > 0
    assert gw.record(st["adds"])["n"] == 1 and "Re-entries: 1" in gw.text(st)
