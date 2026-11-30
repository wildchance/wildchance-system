import asyncio
import time

from services import signal_tracker as st


def _row(entry, sent, stop=0.54784, sym="NZD/USD", side="SELL", src="sniper"):
    return {"symbol": sym, "side": side, "entry": entry, "stop": stop, "targets": [0.54321], "source": src,
            "result": "open", "sent_at": sent, "hits": [], "filled": True}


def test_next_day_resend_with_nudged_entry_is_the_same_trade():
    a, b = _row(0.54552, 1000), _row(0.54511, 1000 + 86400)
    assert st.same_trade(a, b)
    assert not st.same_trade(a, _row(0.54511, 2000, stop=0.5500))          # different stop = different trade
    assert not st.same_trade(a, _row(0.54511, 2000, side="BUY"))


def test_dedupe_marks_the_later_copy_only():
    rows = [_row(0.54552, 1000), _row(0.54511, 90000), _row(0.91413, 500, stop=0.91815, sym="EUR/CHF")]
    assert st.dedupe(rows) == 1
    assert [r["result"] for r in rows] == ["open", "duplicate", "open"]


def test_record_returns_the_existing_open_trade(monkeypatch):
    store = [_row(0.54552, time.time() - 86400)]

    async def load():
        return store

    async def save(rows):
        store[:] = rows
    monkeypatch.setattr(st, "_load", load)
    monkeypatch.setattr(st, "_save", save)
    loop = asyncio.new_event_loop()
    try:
        r = loop.run_until_complete(st.record("NZD/USD", "SELL", 0.54511, 0.54784, [0.54321], "sniper"))
        assert r is store[0] and len(store) == 1
        assert loop.run_until_complete(st.has_open("NZD/USD", "sell"))
        assert not loop.run_until_complete(st.has_open("NZD/USD", "BUY"))
    finally:
        loop.close()


def test_tracker_uses_free_15min_bars_and_throttles():
    src = open("services/signal_tracker.py", encoding="utf-8").read()
    assert '"5min"' not in src and 'interval, n = "15min", 300' in src and "FETCH_EVERY_S" in src
    sn = open("services/sniper.py", encoding="utf-8").read()
    assert "await _st.has_open(sym, side)" in sn
