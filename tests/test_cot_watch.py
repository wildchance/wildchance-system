import datetime as dt

from services import cot_watch as cw


def _rows(nets):
    return [{"date": f"2026-{1 + i // 4:02d}-{1 + (i % 4) * 7:02d}", "nc_long": 100000 + n, "nc_short": 100000}
            for i, n in enumerate(nets)]


def _bars(q1_lo, q1_hi, last):
    d0 = dt.date(2026, 1, 2)
    out = []
    for i in range(70):                                         # Q1: a box from q1_lo to q1_hi
        p = q1_lo + (q1_hi - q1_lo) * (i % 10) / 9
        out.append((d0 + dt.timedelta(days=i), p, p, p, p))
    out.append((dt.date(2026, 11, 27), last, last, last, last))
    return out


def test_new_event_needs_first_week_extreme_and_price_outside_the_box():
    rows = _rows(list(range(0, 60000, 1000)) + [-5000])       # crowd suddenly most short in 3 years
    st = cw.assess("AUD", rows, _bars(0.64, 0.68, 0.635), dt.date(2026, 12, 1))
    assert st["index"] == 0.0 and st["first_week"] and st["crowd"] == "short"
    assert st["trade"] == "BUY AUD/USD" and st["box"]["pos"] < 0 and st["combo"] and st["event"]
    inside = cw.assess("AUD", rows, _bars(0.64, 0.68, 0.66), dt.date(2026, 12, 1))
    assert inside["extreme"] and not inside["combo"] and not inside["event"]


def test_inverted_markets_trade_the_usd_pair_the_other_way():
    rows = _rows(list(range(0, 60000, 1000)) + [30000, 90000])  # specs newly most LONG yen in 3 years
    # USD/JPY far BELOW its yearly box = yen futures far ABOVE theirs → fade side = short yen = BUY USD/JPY
    st = cw.assess("JPY", rows, _bars(150.0, 160.0, 140.0), dt.date(2026, 12, 1))
    assert st["crowd"] == "long" and st["trade"] == "BUY USD/JPY" and st["box"]["pos"] > 1 and st["event"]


def test_box_before_april_uses_last_year():
    assert cw.box_position(_bars(1.0, 1.1, 1.05), dt.date(2027, 2, 1))["year"] == 2026
    assert cw.box_position(_bars(1.0, 1.1, 1.05), dt.date(2026, 2, 1)) is None   # no 2025 box in the data


def test_grade_and_summary():
    e = {"side": "SELL", "entry": 1.10, "status": "open"}
    g = cw.grade(e, 1.078)
    assert g["status"] == "closed" and g["ret_pct"] == 2.0
    s = cw.summary([g, {"status": "open"}])
    assert s == {"events": 2, "open": 1, "closed": 1, "hit_pct": 100, "avg_ret_pct": 2.0, "avg_r": None, "review_at": 60}


def test_cftc_rows_parse():
    raw = [{"report_date_as_yyyy_mm_dd": "2026-11-24T00:00:00.000", "noncomm_positions_long_all": "76529",
            "noncomm_positions_short_all": "261357"}, {"bad": 1}]
    assert cw.cftc_rows(raw) == [{"date": "2026-11-24", "nc_long": 76529, "nc_short": 261357}]


def test_every_market_has_history_and_a_tradable_symbol():
    from services import cot_history
    assert set(cw.MARKETS) == set(cot_history.load()) and set(cw.HISTORY) == set(cw.MARKETS)


def test_box_shown_in_the_traded_pairs_terms():
    rows = _rows(list(range(0, 60000, 1000)) + [30000, 90000])
    st = cw.assess("JPY", rows, _bars(150.0, 160.0, 140.0), dt.date(2026, 12, 1))
    assert st["box_pair"]["pos"] == -1.0 and st["box"]["pos"] > 1     # USD/JPY below its box = yen above


def test_focus_five_tracked_separately():
    book = [{"market": "XAG", "status": "closed", "ret_pct": 3.0}, {"market": "EUR", "status": "closed", "ret_pct": -1.0}]
    assert cw.summary(book, True)["avg_ret_pct"] == 3.0 and cw.summary(book, False)["avg_ret_pct"] == -1.0
    assert set(cw.FOCUS) == {"JPY", "CL", "CAD", "NZD", "XAG"}
    assert "Focus 5" in cw.text({"markets": []}, book)


def test_quarterly_stop_plan_and_r_grading():
    bars = [(dt.date(2026, 10, d), 1.0 + d / 1000, 1.0 + d / 1000 + .002, 1.0 + d / 1000 - .002, 1.0 + d / 1000 + .001)
            for d in range(1, 31)]
    qb = cw.quarter_box(bars + [(dt.date(2026, 11, 2), 1.05, 1.05, 1.05, 1.05)], dt.date(2026, 11, 20))
    assert qb["month"] == "2026-10" and qb["low"] == 1.001 and qb["high"] == 1.031
    assert cw.quarter_box(bars, dt.date(2026, 10, 20)) is None            # October still open → July box (absent)
    plan = cw.trade_plan("BUY", 1.02, qb, 0.004)
    assert round(plan["stop"], 3) == 0.997 and round(plan["risk"], 3) == 0.023
    e = {"side": "BUY", "entry": 1.02, **plan, "status": "open"}
    hit = cw.grade(e, 1.06, [(dt.date(2026, 12, 3), 1.01, 1.01, 0.996, 1.0)])
    assert hit["r"] == -1.0 and hit["exit_how"].startswith("stopped")
    ok = cw.grade(e, 1.066, [(dt.date(2026, 12, 3), 1.03, 1.04, 1.01, 1.03)])
    assert ok["r"] == 2.0 and ok["exit_how"] == "8 weeks"


def test_a_look_never_records_events(monkeypatch):
    import asyncio
    from services import data_store
    store = {}

    async def get(k):
        return store.get(k), None

    async def put(k, v):
        store[k] = v

    rows = _rows(list(range(0, 60000, 1000)) + [-5000])

    async def hist(m):
        return rows

    async def bars(sym):
        return _bars(0.64, 0.68, 0.635)
    monkeypatch.setattr(data_store, "get", get)
    monkeypatch.setattr(data_store, "put", put)
    monkeypatch.setattr(cw, "history", hist)
    monkeypatch.setattr(cw, "_bars", bars)
    loop = asyncio.new_event_loop()
    try:
        look = loop.run_until_complete(cw.run(notify=False, today=dt.date(2026, 12, 1)))
    finally:
        loop.close()
    assert any(m["event"] for m in look["state"]["markets"]) and cw.KEY_BOOK not in store
