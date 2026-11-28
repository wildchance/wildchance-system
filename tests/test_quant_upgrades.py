import math
import random

from services import council_gate, drift, triple_barrier as tb, vol_regime as vr


# ── triple barrier ────────────────────────────────────────────────────────────────
def _b(*hl):
    return [{"t": i, "high": h, "low": lo} for i, (h, lo) in enumerate(hl)]


def test_barriers_tp_stop_tie_timeout_censored():
    assert tb.label("BUY", 100, 99, _b((100.5, 99.5), (101.2, 100.2))) == (1, 2)          # TP1 (1R) first
    assert tb.label("BUY", 100, 99, _b((100.5, 98.9))) == (-1, 1)                         # stop first
    assert tb.label("BUY", 100, 99, _b((101.5, 98.5))) == (-1, 1)                         # tie → stop
    assert tb.label("SELL", 100, 101, _b((100.2, 98.8))) == (1, 1)                        # short side
    flat = _b(*[(100.4, 99.6)] * 48)
    assert tb.label("BUY", 100, 99, flat) == (0, 48)                                      # timed out
    assert tb.label("BUY", 100, 99, flat[:10]) is None                                    # censored, not 0


def test_base_rate_and_gate_value():
    rows = [{"symbol": "XAUUSD", "side": "BUY", "label": 1, "reason": "ENTERED"}] * 6 + \
           [{"symbol": "XAUUSD", "side": "BUY", "label": -1, "reason": "COUNCIL"}] * 6
    br = tb.base_rate(rows, "XAUUSD", "BUY")
    assert br == {"p": round(7 / 14, 3), "n": 12} and tb.base_rate(rows, "XAUUSD", "SELL") is None
    g = tb.gate_value(rows)
    assert g["ENTERED"]["tp1_rate"] == 1.0 and g["COUNCIL"]["tp1_rate"] == 0.0
    assert "review that filter" not in tb.text({"total": 12, "gate_value": g})


# ── volatility regime ─────────────────────────────────────────────────────────────
def _closes(vols):
    rnd, px, out = random.Random(1), 100.0, []
    for v in vols:
        px *= math.exp(rnd.gauss(0, v))
        out.append(px)
    return out


def test_vol_states_and_multipliers():
    calm_end = vr.classify(_closes([0.01] * 250 + [0.002] * 25))
    assert calm_end["state"] == "LOW" and calm_end["stop_mult"] <= 1.0      # 0.9, +0.1 if the last 5 days pick up
    storm = vr.classify(_closes([0.01] * 250 + [0.04] * 25))
    assert storm["state"] == "EXTREME" and storm["stop_mult"] >= 1.4 and storm["risk_mult"] == 0.6
    assert vr.classify(_closes([0.01] * 50)) is None                     # not enough history


def test_quiet_filter_uses_vol_regime():
    quiet = {"atr_pct": 50, "adr_pips": None, "vol": {"state": "LOW", "trend": "contracting", "pct": 8}}
    assert "volatility LOW" in council_gate.quiet_reason("US500", quiet)
    awake = {"atr_pct": 50, "adr_pips": None, "vol": {"state": "LOW", "trend": "expanding", "pct": 8}}
    assert council_gate.quiet_reason("US500", awake) is None


# ── drift ─────────────────────────────────────────────────────────────────────────
def test_agent_drift_recent_and_after_break():
    good = [{"outcome": "held", "votes": {"elliott": 1}, "t": i} for i in range(30)]
    bad = [{"outcome": "broke", "votes": {"elliott": 1}, "t": 100 + i} for i in range(15)]
    items = drift.agent_drift(good + bad, break_ts=50)
    keys = {x["key"] for x in items}
    assert "agent:elliott:recent" in keys and "agent:elliott:break" in keys
    assert drift.agent_drift(good, break_ts=50) == []


def test_signal_drift_pauses_a_reversed_signal():
    import tests.test_signal_lab as T
    from services import signal_lab as sl
    f = sl.build_panel(T._bars())[2]
    ok = {"formula": "-ret", "direction": 1, "oos": {"ic": 0.07}, "name": "rev"}
    wrong_way = {"formula": "ret", "direction": 1, "oos": {"ic": 0.07}, "name": "flipped"}
    names = {x["name"] for x in drift.signal_drift([ok, wrong_way], f)}
    assert names == {"flipped"}


def test_ea_applies_the_stop_multiplier():
    src = open("mt5_bridge/WildChance_PropEA_v4.mq5").read()
    assert 'JsonNum(js, "stop_mult")' in src and "risk *= g_appStopMult" in src
    assert src.index("double   g_appStopMult") < src.index("risk *= g_appStopMult")   # declared before use
    assert src.index("risk *= g_appStopMult") < src.index("CalculateLotSize(risk, riskPct)")
