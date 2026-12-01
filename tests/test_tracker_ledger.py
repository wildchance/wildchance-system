import time

from services import signal_tracker as st


def _sig(sym, side, entry, stop, tps, ts, result="open"):
    s = st.new_signal(sym, side, entry, stop, tps, "sniper", ts=ts)
    s["result"] = result
    return s


def test_owner_ledger_matches_the_audit():
    now = time.time()
    eurusd = _sig("EUR/USD", "BUY", 1.0900, 1.0880, [1.0920, 1.0940, 1.0960], now - 3 * 86400)
    nzd_fri = _sig("NZD/USD", "SELL", 0.5470, 0.5490, [0.5450], now - 4 * 86400)
    eurnzd = _sig("EUR/NZD", "BUY", 2.00149, 1.99619, [2.0068, 2.01211, 2.01576], now - 2 * 86400)
    nzd = _sig("NZD/USD", "SELL", 0.54552, 0.54784, [0.54321, 0.5409, 0.54], now - 86400)
    eurchf = _sig("EUR/CHF", "SELL", 0.91413, 0.91815, [0.91011, 0.90609, 0.90214], now - 2 * 86400)
    extra = _sig("GBP/USD", "SELL", 1.30, 1.31, [1.29], now - 2 * 86400, result="loss")
    extra["pips"] = -100.0
    rows = [eurusd, nzd_fri, eurnzd, nzd, eurchf, extra]
    st.mark_tp(st.find(rows, "EURUSD"), 3)                       # TP1, TP2, TP3 → closed win
    st.mark_close(st.find(rows, "NZDUSD", ("open",)) if False else nzd_fri, "loss")
    st.mark_tp(st.find(rows, "EURNZD"), 1)
    st.mark_tp(nzd, 1)
    st.find(rows, extra["id"][:6], ("loss",)).update(result="void", manual=True)
    s = st.summarise(rows)
    assert (s["open"], s["running_tp"], s["wins"], s["losses"], s["tp_hits"]) == (3, 2, 1, 1, 5)
    assert eurusd["result"] == "win" and eurusd["pips"] > 0 and nzd_fri["pips"] == -20.0
    # audited records are never reset by the automatic replays
    assert st.refill(rows) == 0 and st.force_known(rows) == 0 and st.rescore(rows) == 0
    assert [h["tp"] for h in eurnzd["hits"]] == [1] and eurnzd["stop_now"] == eurnzd["entry"]
    txt = st.review_text(rows, 14, now)
    assert "TP hits 5" in txt and "✍️ audited" in txt and f"`{eurnzd['id'][:6]}`" in txt


def test_data_gap_is_shown(monkeypatch):
    now = time.time()
    monkeypatch.setattr(st, "LAST_CHECK", {"EUR/NZD": {"t": now, "interval": "1h", "bars": 0}})
    txt = st.review_text([_sig("EUR/NZD", "BUY", 2.0, 1.99, [2.01], now - 3600)], 14, now)
    assert "No bars on the last check for: EUR/NZD 0 bars" in txt


def test_audited_ledger_applies_tp1_once_even_without_bars():
    rows = []
    st.seed_missing(rows)                                       # EUR/NZD added by PR 200, no bars yet
    import datetime as dt
    nzd = st.new_signal("NZD/USD", "SELL", 0.54552, 0.54784, [0.54321, 0.5409, 0.54], "sniper",
                        ts=dt.datetime(2026, 11, 30, 6, tzinfo=dt.timezone.utc).timestamp())
    rows.append(nzd)
    assert st.apply_ledger(rows) == 2 and st.apply_ledger(rows) == 0
    s = st.summarise(rows)
    assert s["open"] == 2 and s["running_tp"] == 2 and s["tp_hits"] == 2
    assert all(r["manual"] and r["stop_now"] == r["entry"] for r in rows)
