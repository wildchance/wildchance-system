import datetime as dt

from services import council, elliott as ew


def _bars(path, start=dt.date(2025, 1, 1), noise=0.0):
    """Daily bars walking linearly between the given turning points."""
    out, d = [], start
    for a, b in zip(path, path[1:]):
        n = 12
        for i in range(n):
            p = a + (b - a) * i / n
            out.append({"d": d.isoformat(), "open": p, "high": p * 1.004, "low": p * 0.996, "close": p})
            d += dt.timedelta(days=1)
    return out


def test_zigzag_finds_the_turns():
    piv = ew.zigzag(_bars([100, 130, 115, 160, 145, 175]), dev=8)
    got = [round(p[1]) for p in piv]
    assert got[0] == round(100 * 0.996)                                   # the starting low
    assert got[1:5] == [round(130 * 1.004), round(115 * 0.996), round(160 * 1.004), round(145 * 0.996)]
    assert [p[2] for p in piv][:5] == ["L", "H", "L", "H", "L"]


def test_rules_and_labels():
    up = [(0, 100, "L"), (1, 130, "H"), (2, 115, "L")]
    r = ew.classify(up, 135, htf=1)
    assert r["label"].startswith("wave 3") and r["bias"] == 1 and r["invalidation"] == 115
    assert ew.classify(up, 135, htf=-1)["label"].startswith("wave C")
    bad = [(0, 100, "L"), (1, 130, "H"), (2, 95, "L")]                 # wave 2 beyond the start of 1
    assert not ew.classify(bad, 135)["label"].startswith("wave 3")
    five = [(0, 100, "L"), (1, 130, "H"), (2, 115, "L"), (3, 170, "H"), (4, 150, "L"), (5, 185, "H")]
    done = ew.classify(five, 175)
    assert done["label"].startswith("impulse complete") and done["bias"] == -1
    overlap = [(0, 100, "L"), (1, 130, "H"), (2, 115, "L"), (3, 170, "H"), (4, 125, "L")]   # 4 into 1
    assert not ew.classify(overlap, 140)["label"].startswith("wave 5")


def test_in_progress_leg_and_vote():
    piv = [(0, 82790.9, "H"), (1, 57740.0, "L"), (2, 87446.7, "H")]
    r = ew.classify(piv, 59284.6, htf=-1, leg_ext=55100.0)          # BTC W1 on 28-Nov
    assert r["label"].startswith("trend leg") and r["bias"] == -1 and round(r["targets"][1]) == 46914
    read = {"ok": True, "D1": {"bias": -1, "conf": 0.45, "label": "pullback"}, "W1": {**r}}
    assert council.vote_elliott(read, "SELL")["vote"] == 1
    assert council.vote_elliott(read, "BUY")["vote"] == -1
    mixed = {"ok": True, "D1": {"bias": 1, "conf": 0.6, "label": "x"}, "W1": {**r}}
    assert council.vote_elliott(mixed, "BUY")["vote"] == 0 and council.vote_elliott(None, "BUY")["vote"] == 0


def test_read_end_to_end():
    bars = _bars([100, 140, 120, 180, 160, 200, 170, 230, 210, 260], noise=0)
    r = ew.read(bars)
    assert r["ok"] and set(r) >= {"D1", "W1", "bias", "aligned"} and r["D1"]["swings"] >= 4


def test_btc_thesis_seeded():
    from services import thesis
    th = thesis.load()["BTCUSD"]
    assert th["levels"]["line"] == 75736.38 and th["levels"]["floor"] == 55100
    lg = thesis.leg(th, [{"d": "2026-11-27", "high": 61533, "low": 59850, "close": 60499}], 59284.6)
    assert lg["leg"] == "bounce" and lg["medium"] == -1
