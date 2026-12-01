import datetime as dt

from services import gold_forward as gf

D = dt.date


def _box_year(y, lo=100.0, hi=110.0):
    out = []
    for i in range(70):                                       # Q1 bodies between lo and hi
        p = lo + (hi - lo) * (i % 10) / 9
        out.append((D(y, 1, 2) + dt.timedelta(days=i), p, p + 0.5, p - 0.5, p))
    return out


def test_london_r_and_tps():
    t = {"side": 1, "entry": 2010.0, "stop": 2000.0, "target": 2030.0, "mfe": 2031.0, "exit": 2030.0}
    assert gf.london_r(t) == 2.0
    assert [h["tp"] for h in gf.london_tps(t)] == [1, 2]
    s = {"side": -1, "entry": 2000.0, "stop": 2010.0, "target": 1980.0, "mfe": 1992.0, "exit": 2010.0}
    assert gf.london_r(s) == -1.0 and [h["tp"] for h in gf.london_tps(s)] == []      # 1990 not reached


def test_london_forward_only_high_vol_from_start():
    st = {"gold_london_bo": {"closed": [
        {"id": "a", "opened": "2026-12-03T02:30", "vol": "HIGH", "side": 1, "entry": 1.0, "stop": 0.9, "exit": 1.1},
        {"id": "b", "opened": "2026-12-03T02:30", "vol": "NORMAL", "side": 1, "entry": 1.0, "stop": 0.9, "exit": 1.1},
        {"id": "c", "opened": "2026-11-20T02:30", "vol": "HIGH", "side": 1, "entry": 1.0, "stop": 0.9, "exit": 1.1},
        {"id": "d", "opened": "2026-12-04T02:30", "vol": "HIGH", "side": 1, "entry": 1.0, "exit": 1.1}]}}  # pre-change: no stop
    f = gf.london_forward(st)
    assert [t["id"] for t in f["closed"]] == ["a"] and f["rs"] == [1.0]


def test_yearly_break_retest_hold_with_tps():
    bars = _box_year(2026)                                    # box 100–110 → dev+3 = 130, dev+4 = 140, ½ box = 5
    d = D(2026, 4, 1)
    seq = [(125, 129), (129, 131.5), (131, 133), (129.5, 131), (133, 141), (140, 151)]   # break, retest, run
    for i, (lo_, hi_) in enumerate(seq):
        c = hi_ - 0.5
        bars.append((d + dt.timedelta(days=i), lo_ + 0.5, hi_, lo_, c))
    ts = {t["key"]: t for t in gf.yearly_trades(bars, D(2026, 4, 10))}
    t3 = ts["Y2026:dev+3"]
    assert t3["state"] == "open" and t3["entry"] == 130.0 and t3["stop"] == 125.0 and t3["tps"] == [140.0, 150.0]
    assert [h["tp"] for h in t3["tp_hits"]] == [1, 2] and t3["r_now"] == 4.1
    t4 = ts["Y2026:dev+4"]                                    # close 140.5 > 140, next bar dips to 140 → filled
    assert t4["state"] == "open" and t4["entry"] == 140.0 and t4["fill_date"] == "2026-04-06"


def test_yearly_same_bar_stop_is_a_loss_and_current_year_waits_for_april():
    bars = _box_year(2026)
    bars += [(D(2026, 4, 1), 129, 131, 128, 130.5), (D(2026, 4, 2), 130, 130.5, 124.0, 125)]
    t = {x["key"]: x for x in gf.yearly_trades(bars, D(2026, 4, 3))}["Y2026:dev+3"]
    assert t["state"] == "closed" and t["r"] == -1.0
    assert gf.yearly_trades(_box_year(2027), D(2027, 3, 15)) == []          # 2027 box not usable before April


def test_scoreboard_and_forward_flag():
    assert not gf.scoreboard([1.0] * 10)["council_ready"]
    assert gf.scoreboard([2.0, -1.0, 1.0] * 20)["council_ready"]
    assert gf.is_forward({"break_date": "2026-12-05"}) and not gf.is_forward({"break_date": "2026-11-01"})
