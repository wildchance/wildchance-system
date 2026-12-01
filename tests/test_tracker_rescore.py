import time

from services import signal_tracker as st


def _closed(result, pips, sent, sym="EUR/NZD", entry=2.0000, stop=1.9900, source="sniper"):
    r = st.new_signal(sym, "BUY", entry, stop, [2.0300], source, ts=sent)
    r.update(result=result, pips=pips, closed_at=sent + 72 * 3600)
    return r


def test_cut_by_time_vs_real_stop():
    now = time.time()
    stop_pips = round(st._pips("EUR/NZD", "BUY", 2.0, 1.99), 1)
    assert st.cut_by_time(_closed("loss", -35.0, now))              # marked to market at 72 h
    assert not st.cut_by_time(_closed("loss", stop_pips, now))      # a genuine stop-out stays a loss


def test_rescore_reopens_recent_sniper_cuts_once():
    now = time.time()
    rows = [_closed("loss", -35.0, now - 6 * 86400),                     # EUR/NZD cut at 72 h → re-open
            _closed("loss", -35.0, now - 20 * 86400),                    # too old
            _closed("loss", -35.0, now - 6 * 86400, source="z-setup")]   # not a sniper swing
    assert st.rescore(rows, now) == 1
    r = rows[0]
    assert r["result"] == "open" and r["rescored"] and r["old_result"] == "loss" and r["hold_h"] == 14 * 24
    assert st.rescore(rows, now) == 0                                    # once per record


def test_replayed_swing_credits_the_tp():
    now = time.time()
    r = _closed("loss", -35.0, now - 6 * 86400)
    st.rescore([r], now)
    bars = [{"ts": now - 5 * 86400, "high": 2.004, "low": 1.996, "close": 2.002},
            {"ts": now - 86400, "high": 2.031, "low": 2.015, "close": 2.030}]    # TP yesterday
    st.step(r, bars, now=now)
    assert r["result"] == "win" and r["hits"] and r["pips"] > 0


def test_old_tp_replay_sends_no_late_flash_card():
    src = open("services/signal_tracker.py", encoding="utf-8").read()
    assert 'if s.get("rescored") and time.time() - s["hits"][-1]["ts"] > 2 * 3600:' in src
    assert "dups += rescore(rows)" in src


def test_summary_shows_open_trades_past_tp1_and_banked_pips():
    s = st.new_signal("NZD/USD", "SELL", 0.54552, 0.54784, [0.54321, 0.5409, 0.54], "sniper", ts=0)
    st.step(s, [{"ts": 10, "high": 0.5450, "low": 0.5431, "close": 0.5432}], now=100)   # TP1 hit, still running
    summ = st.summarise([s])
    assert summ["open"] == 1 and summ["running_tp"] == 1 and summ["banked_open_pips"] == 7.7   # 23.1 pips / 3
    assert "banked +7.7 pips" in st.review_text([{**s, "sent_at": time.time()}], 14)


def test_repip_fixes_old_zero_pip_tp1_wins_once():
    r = st.new_signal("USDJPY", "SELL", 159.30, 159.467, [159.064, 158.746], "sniper", ts=0)
    r.update(result="win", pips=0.0, hits=[{"tp": 1, "price": 159.064, "ts": 10}])
    assert st.repip([r]) == 1 and r["pips"] == 11.8
    assert st.repip([r]) == 0
