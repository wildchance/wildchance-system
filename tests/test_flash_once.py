import asyncio
import datetime as dt
import time

from services import flash_card, signal_tracker as st


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _setup(monkeypatch, save_ok=True):
    now = time.time()
    sig = st.new_signal("NZD/USD", "SELL", 0.54552, 0.54784, [0.54321, 0.5409, 0.54], "sniper", ts=now - 3600)
    store = {"rows": [sig]}
    sent = []

    async def load():
        return store["rows"]

    async def save(rows):
        if not save_ok:
            raise RuntimeError("db down")
        store["rows"] = rows

    t = dt.datetime.fromtimestamp(now - 1800, dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    async def bars(*a, **k):                                   # one bar that reaches TP1, every check
        return [{"time": t, "open": 0.5440, "high": 0.5442, "low": 0.5430, "close": 0.5431}]

    async def post(*a, **k):
        sent.append(k.get("key"))
        return {"sent": True}
    monkeypatch.setattr(st, "_load", load)
    monkeypatch.setattr(st, "_save", save)
    monkeypatch.setattr(flash_card, "post", post)
    from services import ohlc_service
    monkeypatch.setattr(ohlc_service, "fetch_ohlc_raw", bars)

    async def no_partials(rows):
        return []
    monkeypatch.setattr(st, "partial_alerts", no_partials)
    return sig, sent


def test_tp1_card_goes_out_once_across_checks(monkeypatch):
    sig, sent = _setup(monkeypatch)
    _run(st._check())
    st._last_fetch.clear()
    sig["last_ts"] = sig["sent_at"] - 300                     # even if the same bars are replayed
    sig["hits"] = []
    _run(st._check())
    assert sent == [f"sig:{sig['id']}:tp1"] and sig["carded"] == [1]
    st._last_fetch.clear()


def test_no_card_when_the_claim_cannot_be_saved(monkeypatch):
    sig, sent = _setup(monkeypatch, save_ok=False)
    try:
        _run(st._check())                                     # the end-of-check save fails too → error, retried
    except RuntimeError:
        pass
    assert sent == [] and sig.get("carded") == []
    st._last_fetch.clear()


def test_flash_dedupe_fails_closed(monkeypatch):
    async def boom(key):
        raise RuntimeError("store down")
    monkeypatch.setattr(flash_card, "_already_posted", boom)
    r = _run(flash_card.post("NZD/USD", "SELL", 0.54552, 0.54321))
    assert r["sent"] is False and "not posted" in r["reason"]
