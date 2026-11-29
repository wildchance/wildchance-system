import datetime as dt
import math

from backtest import btmm


def _bars(n=1200, start=dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc)):
    out, px = [], 100.0
    for i in range(n):
        px *= 1 + 0.004 * math.sin(i / 9) + 0.0006 * math.sin(i / 97)
        out.append({"t": start + dt.timedelta(hours=i), "o": px, "h": px * 1.003, "l": px * 0.997, "c": px * 1.0005})
    return out


def test_lunar_phase():
    assert btmm.lunar_dir(dt.datetime(2000, 1, 8, tzinfo=dt.timezone.utc)) == 1      # 2 days after new moon
    assert btmm.lunar_dir(dt.datetime(2000, 1, 25, tzinfo=dt.timezone.utc)) == -1    # after full moon


def test_signals_have_no_lookahead_and_trades_resolve():
    bars = _bars()
    sig_full = btmm.signals(bars)
    sig_cut = btmm.signals(bars[:1000])
    early = [(s["i"], s["setup"], s["side"]) for s in sig_full if s["i"] < 1000]
    assert early == [(s["i"], s["setup"], s["side"]) for s in sig_cut]               # future bars change nothing
    assert all(s["risk"] > 0 and (s["entry"] - s["sl"]) * s["side"] > 0 for s in sig_full)
    tr = btmm.simulate(bars, sig_full)
    assert all(-1.2 <= t["r"] <= 2.0 for t in tr)
    s = btmm.summary(tr)
    assert s["n"] == len(tr)


def test_simulate_thirds_and_breakeven():
    t0 = dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc)
    b = [{"t": t0 + dt.timedelta(hours=i), "o": 100, "h": 100, "l": 100, "c": 100} for i in range(3)]
    b += [{"t": t0 + dt.timedelta(hours=3), "o": 100, "h": 101.1, "l": 100, "c": 101},     # TP1 (1R)
          {"t": t0 + dt.timedelta(hours=4), "o": 101, "h": 101, "l": 99.9, "c": 100}]      # back to BE
    sig = [{"i": 2, "t": t0, "key": "W1", "setup": "W", "side": 1, "entry": 100.0, "sl": 99.0, "risk": 1.0,
            "q": 7, "loc": "LOD", "level": 3, "blocked": None}]
    tr = btmm.simulate(b, sig, {**btmm.P, "cost_r": 0})
    assert tr[0]["tp_hit"] == 1 and abs(tr[0]["r"] - 1 / 3) < 1e-9                 # 1/3 at 1R, rest at BE
