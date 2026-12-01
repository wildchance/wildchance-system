import datetime as dt

from services import signal_tracker as st

UTC = dt.timezone.utc


def _ts(s):
    return dt.datetime.fromisoformat(s).replace(tzinfo=UTC).timestamp()


def test_seeded_eurnzd_replays_to_tp1_without_cards():
    rows = []
    assert st.seed_missing(rows) == 1 and st.seed_missing(rows) == 0          # once
    s = rows[0]
    assert s["symbol"] == "EUR/NZD" and s["entry"] == 2.00149 and s["carded"] == [1, 2, 3]
    bars = [{"ts": _ts("2026-11-29T22:00"), "open": 2.0018, "high": 2.0024, "low": 2.0012, "close": 2.0021},  # fill
            {"ts": _ts("2026-11-30T12:00"), "open": 2.0080, "high": 2.0106, "low": 2.0075, "close": 2.0090},  # TP1
            {"ts": _ts("2026-12-01T02:00"), "open": 2.0040, "high": 2.0045, "low": 2.0026, "close": 2.0031}]
    ev = st.step(s, bars, now=_ts("2026-12-01T03:00"))
    assert s["filled"] and [h["tp"] for h in s["hits"]] == [1] and s["result"] == "open"   # past TP1, not BE
    assert st.summarise(rows)["running_tp"] == 1 and st.banked_pips(s) == 17.7


def test_refill_turns_the_old_nzdusd_record_into_an_unfilled_limit():
    old = st.new_signal("NZD/USD", "SELL", 0.54552, 0.54784, [0.54321, 0.5409, 0.54], "sniper",
                        ts=_ts("2026-11-30T06:00"))
    old.pop("hold_h")                                                          # pre-197 record
    old["hits"] = [{"tp": 1, "price": 0.54321, "ts": _ts("2026-11-30T14:00")}]  # wrongly credited
    assert st.refill([old]) == 1 and st.refill([old]) == 0
    bars = [{"ts": _ts("2026-11-30T06:00"), "open": 0.5448, "high": 0.5450, "low": 0.5444, "close": 0.5446},  # 5 pips short
            {"ts": _ts("2026-11-30T14:00"), "open": 0.5436, "high": 0.5440, "low": 0.5420, "close": 0.5425}]
    st.step(old, bars, now=_ts("2026-12-01T03:00"))
    assert old["pending"] and not old["filled"] and not old["hits"]             # the limit never traded
    assert "limit not filled" in st.review_text([old], 14, now=_ts("2026-12-01T03:00"))


def test_signal_add_parsing():
    kw = st.parse_add(["EURNZD", "buy", "2.00149", "1.99619", "2.0068,2.01211,2.01576", "2026-11-29T18:01", "sniper"])
    assert kw["symbol"] == "EUR/NZD" and kw["side"] == "BUY" and kw["targets"] == [2.0068, 2.01211, 2.01576]
    assert kw["ts"] == _ts("2026-11-29T18:01") and kw["source"] == "sniper"
    for bad in (["EURNZD", "BUY", "2.0", "2.1", "2.2", "2026-11-29T18:01"], ["EURNZD", "UP", "2", "1", "3", "x"], []):
        try:
            st.parse_add(bad)
            raise AssertionError(bad)
        except ValueError:
            pass


def test_fill_tolerance_counts_a_limit_missed_by_a_pip():
    s = st.new_signal("NZD/USD", "SELL", 0.54552, 0.54784, [0.54321], "sniper", pending=True, ts=0)
    st.step(s, [{"ts": 10, "open": 0.5452, "high": 0.5454, "low": 0.5444, "close": 0.5446}], now=20)
    assert s["filled"]                                         # 1.2 pips short of 0.54552 < 0.1R (2.3 pips)


def test_owner_force_fill_credits_tp1_and_shows_the_near_miss():
    s = st.new_signal("NZD/USD", "SELL", 0.54552, 0.54784, [0.54321, 0.5409, 0.54], "sniper",
                      pending=True, ts=_ts("2026-11-30T06:00"))
    s.update(result="unfilled", carded=[1])
    rows = [s]
    assert st.force_known(rows) == 1 and st.force_known(rows) == 0
    assert s["filled"] and s["result"] == "open" and s["force_key"] == "nzdusd-2026-11-30"
    bars = [{"ts": _ts("2026-11-30T14:00"), "open": 0.5436, "high": 0.5440, "low": 0.54112, "close": 0.5425}]
    st.step(s, bars, now=_ts("2026-12-01T03:00"))
    assert [h["tp"] for h in s["hits"]] == [1] and s["carded"] == [1]      # TP1 credited, no second card
    nm = st.near_miss(s)
    assert nm.startswith("TP2 missed by 2.2 pips")                        # best 0.54112 vs TP2 0.5409
    assert "TP2 missed by" in st.review_text(rows, 14, now=_ts("2026-12-01T03:00"))
