from services import signal_tracker as st


def _sig():
    s = st.new_signal("EUR/NZD", "BUY", 2.00149, 1.99619, [2.0068, 2.01211, 2.01576], "sniper", ts=0)
    s["filled"] = True
    return s


def bar(t, o, h, l, c):
    return {"ts": t, "open": o, "high": h, "low": l, "close": c}


def test_tp1_retest_then_close_back_up_is_flagged_once():
    s = _sig()                                                   # risk 0.0053 → zone = entry .. entry + 0.0013
    ev = st.step(s, [bar(10, 2.0040, 2.0070, 2.0035, 2.0060),     # TP1 2.0068 hit → stop to breakeven
                     bar(20, 2.0050, 2.0052, 2.0024, 2.0030),     # retest: low 2.0024 (0.17R above entry), trigger 2.0052
                     bar(30, 2.0031, 2.0045, 2.0026, 2.0040),     # still under the trigger
                     bar(40, 2.0045, 2.0080, 2.0044, 2.0078)],    # closes back above 2.0052 → held
                 now=50)
    kinds = [e["kind"] for e in ev]
    assert kinds.count("retest_held") == 1 and s["retest_held"] == 40 and s["result"] == "open"
    held = [e for e in ev if e["kind"] == "retest_held"][0]
    assert held["low"] == 2.0024 and "do NOT add" in st.retest_text(s, held)
    st.step(s, [bar(50, 2.0078, 2.0125, 2.0070, 2.0120)], now=60)  # TP2 after the retest
    r = st.summarise([s])["retests"]
    assert r == {"held": 1, "next_tp": 1, "failed": 0}


def test_breakeven_touch_is_not_a_retest_and_no_flag_before_tp1():
    s = _sig()
    st.step(s, [bar(10, 2.0040, 2.0070, 2.0035, 2.0060), bar(20, 2.0050, 2.0052, 2.0010, 2.0030)], now=30)
    assert s["result"] == "win" and not s.get("retest_held")      # breakeven hit: runner out, no retest
    s2 = _sig()
    st.step(s2, [bar(10, 2.0020, 2.0030, 2.0016, 2.0025), bar(20, 2.0025, 2.0060, 2.0024, 2.0058)], now=30)
    assert not s2.get("retest_held")                               # TP1 never hit


def test_live_price_checks_never_judge_a_retest():
    s = _sig()
    st.step(s, [bar(10, 2.0040, 2.0070, 2.0035, 2.0060)], now=20)          # TP1
    st.spot_step(s, 2.0025, now=30)                                         # in the zone (spot)
    ev = st.spot_step(s, 2.0060, now=40)                                    # spot back up
    assert not [e for e in ev if e["kind"] == "retest_held"] and not s.get("retest_held")
    assert s.get("retest_ext") is None                                     # spot never even arms it
