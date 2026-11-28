import datetime as dt

from services import paper_strats as ps

NY = ps.NY


def _b(day, hh, mm, o, h, l, c):
    return {"t": dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=NY), "o": o, "h": h, "l": l, "c": c}


def test_london_breakout_targets_and_stops():
    d0, d1 = dt.date(2026, 12, 7), dt.date(2026, 12, 8)
    asia = [_b(d0, 19 + i // 2, 30 * (i % 2), 100, 101, 99, 100) for i in range(10)]          # box 99–101
    up = [_b(d1, 2, 0, 100, 101.6, 100, 101.5), _b(d1, 3, 0, 101.5, 105.5, 101.4, 105)]    # close > 101, hit 105
    tr = ps.gold_london_bo(asia + up)
    assert tr[0]["side"] == 1 and tr[0]["exit"] == 105 and "target" in tr[0]["why"]
    dn = [_b(d1, 2, 0, 100, 100, 98.5, 98.6), _b(d1, 3, 0, 98.6, 101.2, 98.5, 100.9)]       # short, stop 101
    tr = ps.gold_london_bo(asia + dn)
    assert tr[0]["side"] == -1 and tr[0]["exit"] == 101 and tr[0]["pnl_pct"] < 0
    late = [_b(d1, 6, 0, 100, 102, 100, 101.8)]                                              # after 05:00: ignored
    assert ps.gold_london_bo(asia + late) == []


def test_turtle_soup_sweep_and_close_back_inside():
    bars = []
    prev_mon = dt.date(2026, 11, 30)
    for i in range(5):
        bars.append(_b(prev_mon + dt.timedelta(days=i), 12, 0, 100, 102, 98, 100))          # last week 98–102
    mon = dt.date(2026, 12, 7)
    bars += [_b(mon, 12, 0, 99, 100, 97, 99.5)]                                              # swept 98, closed inside
    bars += [_b(mon + dt.timedelta(days=k), 12, 0, 100, 103, 99, 102) for k in range(1, 5)]
    tr = ps.gold_turtle(bars)
    assert tr and tr[0]["side"] == 1 and tr[0]["entry"] == 99.5 and tr[0]["why"] == "Friday close"


def test_monday_breakout_needs_the_trend():
    bars, d = [], dt.date(2026, 12, 7)
    bars += [_b(d, 12, 0, 100, 101, 99, 100), _b(d + dt.timedelta(days=1), 10, 0, 100, 101.6, 100, 101.5),
             _b(d + dt.timedelta(days=4), 16, 0, 103, 104, 102.5, 103.5)]
    up = [{"d": d - dt.timedelta(days=60 - i), "c": 80.0 + i * 0.5} for i in range(61)]
    tr = ps.btc_monday_bo(bars, up)
    assert tr and tr[0]["side"] == 1 and tr[0]["why"] == "Friday 16:00" and tr[0]["pnl_pct"] > 0
    flat = [{"d": x["d"], "c": 100.0} for x in up]
    assert ps.btc_monday_bo(bars, flat) == []


def test_diff_warmup_then_cards_and_ledger():
    open_t = {"id": "2026-12-08T02:00:00-05:00", "opened": "2026-12-08T02:00:00-05:00", "exit": None, "side": 1, "entry": 1}
    st = {"since": "2026-12-08T09:00:00-05:00", "carry": [open_t["id"]]}
    st, ev = ps.diff(st, [open_t], warmup=True)
    assert ev == [] and st["open_ids"] == [open_t["id"]]
    closed = {**open_t, "exit": 2, "closed": "2026-12-08T10:00:00-05:00", "pnl_pct": 1.0, "why": "x"}
    st, ev = ps.diff(st, [closed], warmup=False)
    assert ev and ev[0]["type"] == "close" and ps.record(st["closed"])["n"] == 1
    old = {"id": "2026-12-01T02:00:00-05:00", "opened": "2026-12-01T02:00:00-05:00", "exit": 3, "pnl_pct": 1.0}
    st, ev = ps.diff(st, [old], warmup=False)
    assert ev == []                                       # before tracking started: ignored
    assert "Paper strategies" in ps.text({"gold_turtle": st})


def test_btc_monday_breakout_takes_profit_at_sunday_cbdr_plus_2sd():
    sun = dt.date(2026, 12, 6)
    bars = [_b(sun, 14 + i, 0, 100, 101, 99, 100) for i in range(6)]                       # Sunday box 99–101
    mon = sun + dt.timedelta(days=1)
    bars += [_b(mon, 12, 0, 100, 102, 99.5, 101)]                                           # Monday high 102
    tue = mon + dt.timedelta(days=1)
    bars += [_b(tue, 10, 0, 101, 102.6, 101, 102.5), _b(tue, 12, 0, 102.5, 105.5, 102.4, 105)]   # +2 SD = 105
    up = [{"d": sun - dt.timedelta(days=60 - i), "c": 80.0 + i * 0.5} for i in range(61)]
    tr = ps.btc_monday_bo(bars, up)
    assert tr[0]["exit"] == 105 and tr[0]["why"] == "target: Sunday CBDR +2 SD"
