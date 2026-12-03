import math

from services import tp_study as ts


def test_one_bad_print_does_not_inflate_sigma():
    clean = [86.0 * math.exp(0.006 * ((-1) ** i)) for i in range(41)]          # ≈ 0.6 % daily swings
    s_clean = ts.sigma_daily(clean)
    dirty = list(clean)
    dirty[20] = 168.0                                                          # one mis-scaled bar
    s_dirty = ts.sigma_daily(dirty)
    assert s_dirty < 2 * s_clean                                               # robust: barely moves


def test_tp3_beyond_6r_is_dropped_tp1_tp2_kept():
    lad = ts.ladder("BUY", 86.919, 86.793, unit=5.1, best_k=1.5)               # the 3 Dec NZD/JPY case
    names = [t["name"] for t in lad["targets"]]
    assert names == ["TP1", "TP2"] and all(t["price"] < 87.2 for t in lad["targets"])
    ok = ts.ladder("BUY", 86.919, 86.793, unit=0.30, best_k=1.5)               # sane unit → TP3 ≈ 3.6R
    assert [t["name"] for t in ok["targets"]] == ["TP1", "TP2", "TP3"] and ok["targets"][2]["rr"] <= ts.TP3_MAX_R


def test_clean_data_keeps_the_usual_stdev():
    import random
    rnd = random.Random(3)
    c = [100.0]
    for _ in range(60):
        c.append(c[-1] * math.exp(rnd.gauss(0, 0.007)))
    r = [math.log(b / a) for a, b in zip(c[-41:], c[-40:])]
    m = sum(r) / len(r)
    plain = math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1))
    assert abs(ts.sigma_daily(c) - plain) / plain < 0.05                       # no behaviour change on clean data
