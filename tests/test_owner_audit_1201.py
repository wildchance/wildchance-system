import datetime as dt

from services import signal_auditor as sa
from services import signal_tracker as st

U = dt.timezone.utc
NOW = dt.datetime(2026, 12, 1, 15, tzinfo=U).timestamp()


def _ts(s):
    return dt.datetime.fromisoformat(s).replace(tzinfo=U).timestamp()


def _prod_like():
    """What the live dashboard showed: 2 open, 1 past TP1, 1 W / 3 L, 2 TP hits."""
    eurusd = st.new_signal("EUR/USD", "SELL", 1.09637, 1.09882, [1.09393, 1.09148, 1.08545], "sniper",
                           ts=_ts("2026-11-24T04:03"))
    eurusd.update(result="win", hits=[{"tp": 1, "price": 1.09393, "ts": 1}], pips=8.1)      # TP2 missed
    fri = st.new_signal("NZD/USD", "SELL", 0.54720, 0.54970, [0.54469, 0.54219, 0.54165], "sniper",
                        ts=_ts("2026-11-27T16:01"))
    fri.update(result="loss", pips=-25.0)
    nzd = st.new_signal("NZD/USD", "SELL", 0.54552, 0.54784, [0.54321, 0.5409, 0.54], "sniper",
                        ts=_ts("2026-11-30T06:00"))
    nzd.update(result="loss", pips=-23.2)                                                 # wrongly closed
    chf = st.new_signal("EUR/CHF", "SELL", 0.91413, 0.91815, [0.91011, 0.90609, 0.90214], "sniper",
                        ts=_ts("2026-11-26T08:00"))
    chf.update(result="loss", pips=-40.2)                                                 # wrongly closed
    eurnzd = st.new_signal("EUR/NZD", "BUY", 2.00149, 1.99619, [2.0068, 2.01211, 2.01576], "sniper",
                           ts=_ts("2026-11-29T18:01"))
    eurnzd["hits"] = [{"tp": 1, "price": 2.0068, "ts": 1}]
    stray = st.new_signal("GBP/USD", "SELL", 1.30, 1.31, [1.29], "sniper", ts=_ts("2026-11-25T08:00"))
    old = st.new_signal("AUD/USD", "BUY", 0.66, 0.65, [0.67], "sniper", ts=_ts("2026-11-10T08:00"))
    old.update(result="loss", pips=-100.0)
    return [eurusd, fri, nzd, chf, eurnzd, stray, old]


def test_audited_book_overrides_whatever_the_replays_did():
    rows = _prod_like()
    assert st.reconcile(rows, now=NOW) > 0 and st.reconcile(rows, now=NOW) == 0         # once
    week = [r for r in rows if r["sent_at"] >= st.AUDIT_FROM]
    s = st.summarise(week)
    assert (s["open"], s["running_tp"], s["wins"], s["losses"], s["tp_hits"]) == (3, 2, 1, 1, 4)
    eurusd, fri, nzd, chf, eurnzd, stray, old = rows
    assert [h["tp"] for h in eurusd["hits"]] == [1, 2] and eurusd["pips"] > 0        # TP1 + TP2 banked
    assert chf["result"] == "open" and not chf["hits"] and chf["stop_now"] == chf["stop"]
    assert nzd["result"] == "open" and nzd["stop_now"] == nzd["entry"] and nzd["carded"] == [1]
    assert stray["result"] == "void" and old["result"] == "loss"                     # outside the window: kept
    # audited trades are never reset by the automatic replays
    assert st.refill(rows) == 0 and st.force_known(rows) == 0 and st.rescore(rows, now=NOW) == 0


def test_missing_records_are_seeded():
    rows = []
    st.reconcile(rows, now=NOW)
    s = st.summarise(rows)
    assert (s["open"], s["running_tp"], s["wins"], s["losses"], s["tp_hits"]) == (3, 2, 1, 1, 4)
    assert "audit-marker" not in st.review_text(rows, 14, NOW)


def test_live_price_credits_the_next_target_and_keeps_the_bar_replay():
    rows = _prod_like()
    st.reconcile(rows, now=NOW)
    eurnzd = rows[4]
    keep = eurnzd["last_ts"]
    ev = st.spot_step(eurnzd, 2.0125, now=NOW + 600)                    # beyond TP2 2.01211
    assert [e["tp"] for e in ev if e["kind"] == "tp"] == [2] and eurnzd["last_ts"] == keep
    ev = st.spot_step(rows[2], 0.5480, now=NOW + 600)                    # NZD/USD back through BE
    assert rows[2]["result"] == "win" and any(e["kind"] == "closed" for e in ev)


def test_auditor_flags_what_the_ledger_missed():
    rows = _prod_like()
    st.reconcile(rows, now=NOW)
    prices = {"EUR/NZD": 2.0125, "NZD/USD": 0.54391, "EUR/CHF": None}
    iss = sa.issues(rows, prices, {"EUR/NZD": {"t": NOW, "bars": 0}}, positions=[], now=NOW)
    txt = "\n".join(iss)
    assert "beyond TP2" in txt and "EUR/CHF" in txt and "no bars on the last check" in txt
    assert "not on the EA account" in txt
    assert sa.headline(st.summarise(rows)).startswith("3 open (2 past TP1) · 1 W / 2 L")  # incl. old loss


def test_eurchf_added_after_the_audit_already_ran():
    rows = []
    st.reconcile(rows, now=NOW)                         # the first deploy: no EUR/CHF card yet
    rows = [r for r in rows if r["symbol"] != "EUR/CHF"]
    rows.append({"id": "audit-marker", "symbol": "-", "side": "-", "entry": 0, "stop": 0, "targets": [],
                 "source": "audit", "result": "void", "sent_at": NOW, "hits": [], "audit": st.AUDIT_KEY})
    assert st.audit_eurchf(rows, now=NOW) == 1 and st.audit_eurchf(rows, now=NOW) == 0
    chf = [r for r in rows if r["symbol"] == "EUR/CHF"]
    assert len(chf) == 1 and chf[0]["result"] == "open" and chf[0]["entry"] == 0.91413 and not chf[0]["hits"]
    s = st.summarise(rows)
    assert (s["open"], s["running_tp"], s["wins"], s["losses"], s["tp_hits"]) == (3, 2, 1, 1, 4)
