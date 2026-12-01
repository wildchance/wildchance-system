from services import live_trades as lt

SIGS = [{"symbol": "NZD/USD", "side": "SELL", "entry": 0.54552, "stop": 0.54784, "targets": [0.54321, 0.5409, 0.54],
         "result": "open", "source": "sniper"},
        {"symbol": "EUR/CHF", "side": "SELL", "entry": 0.91413, "stop": 0.91815, "targets": [0.91011, 0.90609, 0.90214],
         "result": "open", "source": "sniper"}]


def test_canon_broker_names():
    assert lt.canon("NZDUSD.m") == "NZD/USD" and lt.canon("eurchf") == "EUR/CHF" and lt.canon("XAUUSDm") == "XAU/USD"
    assert lt.canon("NAS100") == "NAS100"


def test_position_progress_against_the_signal():
    pos = {"ticket": 1, "symbol": "EURCHF", "side": "SELL", "volume": 0.01, "entry": 0.91520, "sl": 0.91815,
           "tp": 0.90214, "price": 0.91320, "profit": 2.1, "magic": 0}
    sig = lt.link(pos, SIGS)
    assert sig["source"] == "sniper"
    g = lt.progress(pos, sig)
    assert g["r_now"] == 0.68 and g["to_sl_r"] == 1.68 and g["tp_hit"] == [] and g["next_tp"] == 0.91011


def test_unfilled_limit_flags_the_move_that_ran():
    o = {"ticket": 9, "symbol": "NZDUSD", "type": "SELL LIMIT", "volume": 0.01, "entry": 0.54552, "price": 0.54300}
    sig = lt.link({**o, "side": "SELL"}, SIGS)
    g = lt.order_progress(o, sig)
    assert g["ran_without_fill"] and g["dist_pct"] > 0


def test_milestones_once_each_and_close():
    prev = {}
    pos = [{"ticket": 1, "symbol": "EURCHF", "side": "SELL", "volume": 0.01, "entry": 0.9152, "sl": 0.91815,
            "tp": 0.90214, "price": 0.9140, "profit": 1.0, "magic": 0}]
    first = lt.milestones(prev, pos, [], {1: {"r_now": 0.4, "to_sl_r": 1.4}}, {})
    assert first == []                                                     # first look: learn, no "filled" spam
    up = lt.milestones(prev, pos, [], {1: {"r_now": 1.05, "to_sl_r": 2.0}}, {})
    assert len(up) == 1 and "+1R" in up[0] and "manual trade" in up[0]
    assert lt.milestones(prev, pos, [], {1: {"r_now": 1.2, "to_sl_r": 2.2}}, {}) == []
    gone = lt.milestones(prev, [], [], {}, {})
    assert gone and gone[0].startswith("🏁 closed: EUR/CHF SELL")
    new = lt.milestones(prev, [{**pos[0], "ticket": 2}], [], {2: {}}, {})
    assert new and new[0].startswith("✅ filled / opened")


def test_ea_pushes_positions_and_orders():
    src = open("mt5_bridge/WildChance_PropEA_v4.mq5", encoding="utf-8").read()
    assert "BookJson()" in src and "\\\"all_positions\\\"" in src and "BookSignature()" in src
    assert '#property version   "4.72"' in src
