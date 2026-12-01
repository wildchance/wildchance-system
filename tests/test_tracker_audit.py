import time

from services import signal_tracker as st


def test_limit_entry_away_from_price_is_pending():
    # NZD/USD: sell at 0.54552, stop 0.54784 (risk 23 pips), price already 0.5439 → a resting limit
    assert st.is_limit("SELL", 0.54552, 0.54784, 0.54392)
    assert not st.is_limit("SELL", 0.54552, 0.54784, 0.54548)        # within 0.1R: a market fill
    assert st.is_limit("BUY", 3600.0, 3580.0, 3620.0) and not st.is_limit("BUY", 3600.0, 3580.0, None)


def test_pending_signal_only_fills_when_price_trades_through():
    s = st.new_signal("NZD/USD", "SELL", 0.54552, 0.54784, [0.54321], "sniper", pending=True, ts=0)
    st.step(s, [{"ts": 10, "high": 0.54450, "low": 0.54300, "close": 0.54320}], now=100)
    assert not s["filled"] and s["result"] == "open" and not s["hits"]      # TP1 price, but never filled
    st.step(s, [{"ts": 20, "high": 0.54560, "low": 0.54500, "close": 0.54520}], now=200)
    assert s["filled"]


def test_unfilled_limit_expires_as_unfilled_not_breakeven():
    s = st.new_signal("NZD/USD", "SELL", 0.54552, 0.54784, [0.54321], "z-setup", pending=True, ts=0)
    st.step(s, [{"ts": 10, "high": 0.5445, "low": 0.5430, "close": 0.5432}], now=49 * 3600)
    assert s["result"] == "unfilled"
    summ = st.summarise([s])
    assert summ["unfilled"] == 1 and summ["breakeven"] == 0 and summ["closed"] == 0


def test_swing_sniper_is_not_cut_at_72_hours():
    old = st.new_signal("EUR/NZD", "BUY", 2.000, 1.990, [2.030], "sniper", ts=0)
    old.pop("hold_h")                                                    # a record written before this fix
    assert st.hold_hours(old) == 14 * 24
    st.step(old, [{"ts": 10, "high": 2.004, "low": 1.996, "close": 2.002}], now=5 * 24 * 3600)
    assert old["result"] == "open"                                       # day 5: still running
    st.step(old, [{"ts": 6 * 86400, "high": 2.031, "low": 2.010, "close": 2.030}], now=6 * 86400)
    assert old["result"] == "win" and old["hits"]                        # TP a week later is credited
    intraday = st.new_signal("EUR/USD", "BUY", 1.10, 1.099, [1.102], "sniper", ts=0, hold_h=72)
    st.step(intraday, [{"ts": 10, "high": 1.1005, "low": 1.0995, "close": 1.1001}], now=73 * 3600)
    assert intraday["result"] != "open"


def test_review_text_lists_fill_state_and_time_left():
    now = time.time()
    rows = [st.new_signal("NZD/USD", "SELL", 0.54552, 0.54784, [0.54321], "sniper", pending=True, ts=now - 3600),
            {**st.new_signal("EUR/CHF", "SELL", 0.91413, 0.91815, [0.91011], "sniper", ts=now - 7200),
             "result": "loss", "pips": -40.2}]
    txt = st.review_text(rows, 14, now)
    assert "limit not filled" in txt and "d left" in txt and "❌" in txt and "-40.2 pips" in txt
