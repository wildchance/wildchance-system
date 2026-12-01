import asyncio

from services import signal_tracker as st


def test_open_trades_outside_the_scan_get_their_overbought_oversold_check(monkeypatch):
    from services import intraday_service as isvc, realtime
    monkeypatch.setattr(isvc, "LAST_SCAN", {"t": 0, "results": []})       # scan stale / not covering NZD
    asked = []

    async def free_z(sym, window=20):
        asked.append(sym)
        return {"z": -2.2, "last_close": 0.5441, "ok": True}
    sent = []

    async def alert_once(key, text, ttl_hours=72):
        sent.append(text)
        return True
    monkeypatch.setattr(st, "_free_z", free_z)
    monkeypatch.setattr(realtime, "alert_once", alert_once)
    s = st.new_signal("NZD/USD", "SELL", 0.54552, 0.54784, [0.54321, 0.5409, 0.54], "sniper", ts=0)
    s["filled"] = True
    loop = asyncio.new_event_loop()
    try:
        out = loop.run_until_complete(st.partial_alerts([s]))
    finally:
        loop.close()
    assert asked == ["NZD/USD"] and out and out[0]["z"] == -2.2 and "oversold" in sent[0]
    assert s["partial_alerted"]
