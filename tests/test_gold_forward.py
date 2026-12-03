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


def test_turtle_forward_trend_down_only():
    st = {"gold_turtle": {"closed": [
        {"id": "a", "opened": "2026-12-07T16:00", "trend": "DOWN", "side": 1, "entry": 100.0, "stop": 98.0, "exit": 104.0},
        {"id": "b", "opened": "2026-12-07T16:00", "trend": "UP", "side": 1, "entry": 100.0, "stop": 98.0, "exit": 104.0}]}}
    f = gf.turtle_forward(st)
    assert [t["id"] for t in f["closed"]] == ["a"] and f["rs"] == [2.0]


def test_trend_tag_uses_only_prior_closes():
    from services import paper_strats as ps
    hist = [{"d": D(2026, 9, 1) + dt.timedelta(days=i), "c": 200.0 - i} for i in range(80)]   # falling
    t = [{"opened": (D(2026, 9, 1) + dt.timedelta(days=79)).isoformat() + "T16:00"}]
    assert ps.tag_trend(t, hist)[0]["trend"] == "DOWN"
    assert ps.fkey({"trend": "DOWN"}) == "trend" and ps.fkey({"vol": "HIGH"}) == "vol"


def test_gold_silver_breakdown_episode_and_grade():
    import random
    rnd = random.Random(7)
    g, s = [100.0], [20.0]
    for i in range(1, 140):
        if i < 90:                                            # moving together, gold trending up
            r = 0.004 + rnd.gauss(0, 0.004)
            g.append(g[-1] * (1 + r))
            s.append(s[-1] * (1 + r + rnd.gauss(0, 0.001)))
        else:                                                 # decoupled, then gold falls
            g.append(g[-1] * (1 - 0.004 + rnd.gauss(0, 0.004)))
            s.append(s[-1] * (1 + rnd.gauss(0, 0.012)))
    days = [D(2026, 1, 1) + dt.timedelta(days=i) for i in range(140)]
    gold = [(d, p, p, p, p) for d, p in zip(days, g)]
    silver = [(d, p, p, p, p) for d, p in zip(days, s)]
    eps = gf.gs_episodes(gold, silver)
    assert eps and eps[0]["corr"] < 0.5 and eps[0]["prior_trend"] == 1
    assert eps[0]["state"] == "closed" and eps[0]["reversed"] is True
    assert gf.corr20([1.0] * 5, [1.0] * 5) is None


def test_gold_silver_window_starting_inside_a_breakdown_invents_no_episode():
    import random
    rnd = random.Random(3)
    g, s = [100.0], [20.0]
    for i in range(1, 80):                                    # decoupled from the very start
        g.append(g[-1] * (1 + rnd.gauss(0, 0.005)))
        s.append(s[-1] * (1 + rnd.gauss(0, 0.012)))
    days = [D(2027, 1, 1) + dt.timedelta(days=i) for i in range(80)]
    gold = [(d, p, p, p, p) for d, p in zip(days, g)]
    silver = [(d, p, p, p, p) for d, p in zip(days, s)]
    for cut in (0, 5, 10):                                    # the sliding window moves daily
        assert gf.gs_episodes(gold[cut:], silver) == []


def test_a_look_without_notify_does_not_swallow_alerts(monkeypatch):
    import asyncio
    from services import data_store, paper_strats
    store = {paper_strats.KEY: {"gold_london_bo": {"closed": [
        {"id": "x", "opened": "2026-12-03T02:30", "vol": "HIGH", "side": 1, "entry": 2000.0, "stop": 1990.0,
         "target": 2030.0, "mfe": 2012.0, "exit": 2030.0, "why": "target"}]}}}

    async def get(k):
        return store.get(k), None

    async def put(k, v):
        store[k] = v

    async def daily(sym, n):
        return []
    monkeypatch.setattr(data_store, "get", get)
    monkeypatch.setattr(data_store, "put", put)
    monkeypatch.setattr(gf, "_daily", daily)
    loop = asyncio.new_event_loop()
    try:
        look = loop.run_until_complete(gf.run(notify=False, today=D(2026, 12, 3)))
        assert look["news"] and not store[gf.KEY]["claimed"]               # seen, not claimed
        from services import owner_notify, flash_card, signal_ladder

        async def nop(*a, **k):
            return {"sent": True}
        monkeypatch.setattr(owner_notify, "send", nop)
        monkeypatch.setattr(flash_card, "send_owner_card", nop)
        monkeypatch.setattr(signal_ladder, "safe_send", nop)
        real = loop.run_until_complete(gf.run(notify=True, today=D(2026, 12, 3)))
        assert real["news"] == look["news"] and store[gf.KEY]["claimed"]  # the scheduled run still announces
    finally:
        loop.close()


def test_btc_forward_counts_only_forward_trades_with_a_stop():
    st = {"btc_monday_bo": {"closed": [
        {"id": "a", "opened": "2026-12-03T04:00", "side": -1, "entry": 57451.34, "stop": 60650.0, "target": 54959.76,
         "exit": 54959.76, "pnl_pct": 4.30},
        {"id": "b", "opened": "2026-11-24T04:00", "side": -1, "entry": 1.0, "stop": 2.0, "exit": 0.5, "pnl_pct": 1.0},
        {"id": "c", "opened": "2026-12-04T04:00", "side": -1, "entry": 1.0, "exit": 0.5, "pnl_pct": 1.0}]}}
    f = gf.btc_forward(st)
    assert [t["id"] for t in f["closed"]] == ["a"] and f["rs"] == [0.78]
