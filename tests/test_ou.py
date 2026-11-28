import math
import random

from services import council, ou


def _ou_path(hl=5.0, n=300, sd=0.01, seed=5, mu=0.0):
    rnd, x, xs = random.Random(seed), mu, []
    th = math.log(2) / hl
    for _ in range(n):
        x += th * (mu - x) + rnd.gauss(0, sd)
        xs.append(x)
    return xs


def test_fit_recovers_half_life_and_rejects_random_walk():
    f = ou.fit(_ou_path(hl=5, n=600)[-400:])
    assert f["state"] == "REVERTING" and 3 <= f["half_life"] <= 8
    rnd, rw = random.Random(2), [0.0]
    for _ in range(250):
        rw.append(rw[-1] + rnd.gauss(0, 0.01))
    assert ou.fit(rw)["state"] in ("TRENDING", "WEAK")
    trend = [0.002 * i for i in range(200)]
    assert ou.fit(trend)["state"] == "TRENDING"


def test_fade_gate_and_vote():
    rev = {"state": "REVERTING", "t": -4, "half_life": 4.0, "z": 2.1, "mean": 1.0}
    assert ou.fade_gate(rev, "SELL")[0] and not ou.fade_gate(rev, "BUY")[0]
    assert not ou.fade_gate({"state": "TRENDING", "t": -1.1}, "SELL")[0]
    assert council.vote_meanrev(rev, "SELL")["vote"] == 1          # back toward the mean
    assert council.vote_meanrev(rev, "BUY")["vote"] == -1          # chasing the stretch
    assert council.vote_meanrev({**rev, "z": 0.5}, "SELL")["vote"] == 0
    assert council.vote_meanrev({**rev, "state": "TRENDING"}, "SELL")["vote"] == 0


def test_pairs_cointegration_and_signal():
    rnd = random.Random(7)
    b, a, px = [], [], 100.0
    spread = _ou_path(hl=4, n=300, sd=0.004, seed=9)
    for s in spread:
        px *= math.exp(rnd.gauss(0, 0.01))
        b.append(px)
        a.append(math.exp(1.5 * math.log(px) + s))               # A ≈ B^1.5 × mean-reverting noise
    f = ou.fit_pair(a, b)
    assert f["cointegrated"] and abs(f["beta"] - 1.5) < 0.1
    assert ou.pair_signal({**f, "z": 2.4})["action"] == "SELL spread"
    assert ou.pair_signal({**f, "z": -2.2})["action"] == "BUY spread"
    assert ou.pair_signal({**f, "z": 3.8})["action"] == "stand aside"
    rnd2, walk_a, walk_b = random.Random(3), [100.0], [50.0]
    for _ in range(299):
        walk_a.append(walk_a[-1] * math.exp(rnd2.gauss(0, 0.01)))
        walk_b.append(walk_b[-1] * math.exp(rnd2.gauss(0, 0.01)))
    assert ou.pair_signal(ou.fit_pair(walk_a, walk_b))["action"] == "none"


def test_price_bands_and_text():
    closes = [math.exp(4.6 + x) for x in _ou_path(hl=4, n=200)]
    f = ou.fit_prices(closes)
    assert f["bands"][-2] < f["mean"] < f["bands"][2]
    assert "half-life" in ou.line("TEST", f)
    assert "Pairs" in ou.pairs_text([{"pair": "A/B", "name": "A / B", "fit": None, "signal": {"action": "none"}}])
