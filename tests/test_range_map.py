import datetime as dt

from services import range_map as rm


def _day(d, o, h, l, c):
    return {"d": d.isoformat(), "open": o, "high": h, "low": l, "close": c}


def _week(monday, ohlc):
    return [_day(monday + dt.timedelta(days=i), *x) for i, x in enumerate(ohlc)]


def test_periods_group_and_sunday_joins_monday():
    sun = dt.date(2026, 11, 29)                    # Sunday session belongs to Monday 30-Nov
    bars = [_day(sun, 1, 2, 0.5, 1.5), _day(sun + dt.timedelta(days=1), 1.5, 3, 1, 2)]
    w = rm.periods(bars, "W")
    assert len(w) == 1 and w[0]["high"] == 3 and w[0]["low"] == 0.5


def test_expected_range_clusters_then_reverts():
    calm = [{"open": 100, "high": 101, "low": 100} for _ in range(20)]
    storm = calm + [{"open": 100, "high": 105, "low": 100} for _ in range(5)]
    e_calm, e_storm = rm.expected_range(calm, 6), rm.expected_range(storm, 6)
    assert abs(e_calm - 0.01) < 1e-9
    assert 0.01 < e_storm < 0.05                     # higher after big ranges, pulled back to the median


def test_reach_and_exhaustion():
    p = rm.reach({"open": 100, "high": 104, "low": 99}, 0.06)
    assert p["expected"] == 6 and p["up_reach"] == 105 and p["down_reach"] == 98 and p["used_pct"] == 83
    r = {"price": 104.9, "periods": {"W": p}}
    assert "late to buy" in rm.exhausted(r, "BUY") and rm.exhausted(r, "SELL") is None


def test_sd_labels():
    assert rm.sd_label(0) == "box high" and rm.sd_label(-1) == "box low" and rm.sd_label(-0.5) == "box mid"
    assert rm.sd_label(1.5) == "+1.5 SD" and rm.sd_label(-2) == "−1 SD"


def test_weekly_profiles():
    mon = dt.date(2026, 12, 7)
    tue_low = _week(mon, [(100, 101, 99, 100), (100, 100.5, 97, 99), (99, 102, 98.5, 101.5)])
    c = rm.classify_week(tue_low, 1, htf_hi=110, htf_lo=90, exp_w=6)
    assert c["name"] == "Classic Tuesday Low of the Week" and c["extreme_in"] == ("low", 97)
    tue_high = _week(mon, [(100, 101, 99, 100), (100, 103, 99.5, 101), (101, 101.5, 98, 98.5)])
    assert rm.classify_week(tue_high, -1, 110, 90, 6)["name"] == "Classic Tuesday High of the Week"
    wed_rev = _week(mon, [(100, 100.5, 99.5, 100), (100, 100.6, 99.6, 100.1), (100, 101, 90.5, 100.8)])
    assert rm.classify_week(wed_rev, 1, 110, 90, 6)["name"] == "Wednesday Weekly Bullish Reversal"
    thu = _week(mon, [(100, 100.8, 99.6, 100), (100, 100.7, 99.5, 100.2), (100, 100.9, 99.7, 100.1),
                      (100, 100.5, 98, 100.4)])
    assert rm.classify_week(thu, 1, 110, 90, 6)["name"] == "Consolidation Thursday Bullish Reversal"
    assert rm.classify_week(tue_low[:1], 1, 110, 90, 6)["name"].startswith("forming")


def test_hit_rates_only_use_bars_up_to_wednesday():
    start, bars, px = dt.date(2025, 1, 6), [], 100.0
    for w in range(40):                               # Tuesday low every week, Friday plunge on odd weeks
        mon = start + dt.timedelta(weeks=w)
        fri_low = px - 6 if w % 2 else px - 0.5
        bars += _week(mon, [(px, px + 1, px - 1, px), (px, px + 0.5, px - 3, px - 1), (px - 1, px + 2, px - 1.5, px + 1.5),
                            (px + 1.5, px + 3, px + 1, px + 2.5), (px + 2.5, px + 3, fri_low, px + 1)])
        px += 1
    hr = rm.profile_hit_rates(bars, weeks=40)["Classic Tuesday Low of the Week"]
    assert 0.3 < hr["hit"] < 0.7                    # the later Friday plunges are NOT known on Wednesday


def test_build_and_text_end_to_end():
    start, bars, px = dt.date(2025, 1, 6), [], 100.0
    for i in range(300):
        d = start + dt.timedelta(days=i)
        if d.weekday() >= 5:
            continue
        bars.append(_day(d, px, px * 1.01, px * 0.99, px * 1.002))
        px *= 1.002
    r = rm.build(bars, "TEST")
    assert r["ok"] and set(r["periods"]) >= {"D", "W", "M", "Y"}
    t = rm.text(r)
    assert "range map" in t and "Weekly profile" in t and "e+0" not in t


def test_conditions_sweeps_and_multi_touch():
    mon = dt.date(2026, 12, 7)
    prev = _week(mon - dt.timedelta(days=7), [(100, 101, 99, 100)] * 5)
    swept = _week(mon, [(100, 101, 99, 100), (100, 100.5, 97, 99), (99, 100, 96.8, 99.5)])
    c = rm.conditions(swept, prev, tol=0.3)
    assert "Tue low swept & reclaimed" in c and "Tue high untested" in c and "double bottom" in c
    broken = _week(mon, [(100, 101, 99, 100), (100, 100.5, 97, 99), (99, 99.5, 96, 96.5)])
    assert "Tue low broken" in rm.conditions(broken, prev, 0.3)
    tops = _week(mon, [(100, 103, 99, 102), (102, 103.1, 101, 102), (102, 102.95, 101, 101.5)])
    assert "triple top" in rm.conditions(tops, prev, 0.3)


def test_wilson_lower_bound_keeps_small_samples_humble():
    assert rm.wilson_low(3, 3) < 0.7 and rm.wilson_low(30, 30) > 0.9 and rm.wilson_low(0, 0) == 0.0


def test_saturday_closes_the_crypto_week():
    sat = dt.date(2026, 12, 12)
    assert rm.wd(_day(sat, 1, 1, 1, 1)) == 4 and rm.wd(_day(sat + dt.timedelta(days=1), 1, 1, 1, 1)) == 0


def test_monday_raids_sundays_range():
    sun = dt.date(2026, 12, 6)
    mk = lambda d, o, h, l, c: _day(d, o, h, l, c)                      # noqa: E731
    days = [mk(sun, 100, 101, 99, 100), mk(sun + dt.timedelta(days=1), 100, 100.5, 98.5, 100.2)]
    c = rm.conditions(days, [], tol=0.1)
    assert "Mon swept Sun low & reclaimed" in c and "Mon broke Sun low" not in c
    days[1] = mk(sun + dt.timedelta(days=1), 100, 102, 99.5, 101.5)
    assert "Mon broke Sun high" in rm.conditions(days, [], 0.1)
    days[1] = mk(sun + dt.timedelta(days=1), 100, 100.8, 99.2, 100)
    assert "Mon inside Sun range" in rm.conditions(days, [], 0.1)
    assert not any(x.startswith("Mon") for x in rm.conditions(days[1:], [], 0.1))   # no Sunday session


def test_momentum_condition():
    mon = dt.date(2026, 12, 7)
    days = _week(mon, [(100, 101, 99, 100), (100, 100.5, 97, 99), (99, 102, 98.5, 101.5)])
    up = rm.conditions(days, [], 0.3, closes=[90.0] * 25 + [95.0, 98, 100, 101, 102, 103, 104])
    down = rm.conditions(days, [], 0.3, closes=[120.0] * 25 + [110.0, 108, 106, 105, 104, 103, 102])
    assert "30d momentum up" in up and "30d momentum down" in down
    assert not any(c.startswith("30d") for c in rm.conditions(days, [], 0.3, closes=[100.0] * 5))


def test_asian_projection_buckets_and_odds():
    import random
    from zoneinfo import ZoneInfo
    ny, rnd, bars, px = ZoneInfo("America/New_York"), random.Random(4), [], 100.0
    start = dt.datetime(2026, 6, 1, 0, 0, tzinfo=ny)
    for i in range(48 * 90):
        t = start + dt.timedelta(minutes=30 * i)
        vol = 0.0005 if t.hour >= 19 else 0.003 * (1 + (i // 48) % 3)       # quiet Asia, busy sessions
        nxt = px * (1 + rnd.gauss(0, vol))
        bars.append({"t": t.astimezone(dt.timezone.utc), "open": px, "high": max(px, nxt) * (1 + vol / 2),
                     "low": min(px, nxt) * (1 - vol / 2), "close": nxt})
        px = nxt
    a = rm.asian_projection(bars, now=bars[-1]["t"])
    assert a and a["bucket"] in ("small", "mid", "large") and a["n"] >= 10
    assert a["odds"][1] >= a["odds"][2] >= a["odds"][3] >= a["odds"][4]
    assert a["levels"][1][0] > a["box"][1] > a["box"][0] > a["levels"][1][1]
    assert "Asian box" in rm.asia_text(a) and "not enough" in rm.asia_text(None)
