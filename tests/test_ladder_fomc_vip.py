import asyncio
import datetime as dt

from services import fomc_brief, signal_ladder


def _run(c):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(c)
    finally:
        loop.close()


def test_ladder_renders_one_row_per_tp_and_caption():
    png = signal_ladder.render("NZD/USD", "SELL", 0.54722, 0.5497, [0.54469, 0.54219, 0.54165])
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 10000
    cap = signal_ladder.caption("NZD/USD", "SELL", 0.54722, 0.5497, [0.54469, 0.54219], "🪜 x")
    assert "SELL NZDUSD @ 0.54722 · SL 0.54970 · TP1 0.54469 · TP2 0.54219" in cap


def _fake_store(monkeypatch):
    from services import data_store
    store = {}

    async def get(k):
        return store.get(k), None

    async def put(k, v):
        store[k] = v
    monkeypatch.setattr(data_store, "get", get)
    monkeypatch.setattr(data_store, "put", put)
    return store


class _Resp:
    status_code = 200


def _fake_http(monkeypatch, calls):
    import httpx

    class C:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, data=None, files=None):
            calls.append((url.rsplit("/", 1)[-1], data["chat_id"]))
            return _Resp()
    monkeypatch.setattr(httpx, "AsyncClient", C)


def test_council_ladder_goes_to_group_and_owner_once(monkeypatch):
    store = _fake_store(monkeypatch)
    calls = []
    _fake_http(monkeypatch, calls)
    from services import owner_notify, telegram_service
    monkeypatch.setattr(owner_notify, "BOT_TOKEN", "t")
    monkeypatch.setattr(owner_notify, "OWNER_CHAT_ID", "owner")
    monkeypatch.setattr(telegram_service, "BOT_TOKEN", "t")
    monkeypatch.setattr(telegram_service, "CHAT_ID", "group")
    r = _run(signal_ladder.send("CAD/CHF", "SELL", 0.58868, 0.5909, [0.58646, 0.58424, 0.58359], "sniper", True, "k1"))
    assert r["group"] and r["owner"] and calls == [("sendPhoto", "group"), ("sendDocument", "owner")]
    again = _run(signal_ladder.send("CAD/CHF", "SELL", 0.58868, 0.5909, [0.58646], "sniper", True, "k1"))
    assert not again["sent"] and len(calls) == 2                                   # never twice
    calls.clear()
    _run(signal_ladder.send("XAG/USD", "BUY", 42.9, 41.0, [44.8], "COT watch", False, "k2"))
    assert calls == [("sendDocument", "owner")]                                    # under review: owner only
    assert [x["council"] for x in store[signal_ladder.LOG_KEY]] == [True, False]


def test_fomc_event_and_line():
    ev = [{"ccy": "USD", "title": "Federal Funds Rate", "time_utc": "2026-12-09T19:00:00+00:00"}]
    assert fomc_brief.fomc_event(ev, dt.date(2026, 12, 9)) and not fomc_brief.fomc_event(ev, dt.date(2026, 12, 8))
    ell = {"ok": True, "bias": -1, "aligned": True, "D1": {"label": "wave 3 (momentum)"}}
    ln = fomc_brief.line("EUR/USD", ell, {"index": 10.3, "extreme": False},
                         {"pct": 27, "state": "against"}, {"pct": 42, "state": "with"},
                         [{"ccy": "EUR", "title": "CPI Flash", "time_utc": "2026-12-09T10:00:00+00:00"}])
    assert "🔴 SELL (W1+D1 aligned)" in ln and "Fed: break ↑ 27% / ↓ 42% ⚠️against-side ↑" in ln
    assert "COT 10" in ln and "EUR CPI Flash 12-09 10:00" in ln
    assert fomc_brief.ccys("USD/JPY") == ["USD", "JPY"] and fomc_brief.ccys("XAU/USD") == ["USD"]


def test_vip_page_public_shell_private_data():
    from services import access
    assert "/terminal/vip" in access.PUBLIC_EXACT and "/terminal/vip/data" not in access.PUBLIC_EXACT
    from routes import terminal
    html = open(terminal._VIP_PAGE, encoding="utf-8").read()
    assert "WILDCHANCE VIP DESK" in html and "/terminal/vip/data" in html
    assert [t["cmd"] for t in terminal.TRACKERS] == ["/cot", "/focus", "/goldfwd", "/fed", "/audit", "/fomc", "/odds"]


def test_ladder_command_uses_the_tracked_signal_and_the_same_key(monkeypatch):
    from handlers import hub_handler as hh
    from services import signal_tracker
    sent = []

    async def load():
        return [{"symbol": "CAD/CHF", "side": "SELL", "entry": 0.58868, "stop": 0.5909,
                 "targets": [0.58646, 0.58424, 0.58359], "source": "sniper", "result": "open", "sent_at": 1}]

    async def send(sym, side, e, sl, tps, src, council, key, note=None):
        sent.append((sym, side, e, sl, tps, council, key))
        return {"sent": True, "group": True, "owner": True}
    monkeypatch.setattr(signal_tracker, "_load", load)
    monkeypatch.setattr(signal_ladder, "send", send)
    out = _run(hh._ladder_text(["CADCHF"]))
    assert sent == [("CAD/CHF", "SELL", 0.58868, 0.5909, [0.58646, 0.58424, 0.58359], True, "sniper:CAD/CHF:SELL:0.58868")]
    assert "Ladder sent" in out and "group ✅" in out
    out = _run(hh._ladder_text(["EURUSD", "SELL", "1.09", "1.08", "1.07"]))   # stop on the wrong side
    assert "losing side" in out


def test_ladder_command_matches_with_or_without_slash(monkeypatch):
    from handlers import hub_handler as hh
    from services import signal_tracker
    sent = []

    async def load():
        return [{"symbol": "CADCHF", "side": "SELL", "entry": 0.58868, "stop": 0.5909, "targets": [0.58646],
                 "source": "sniper+z", "result": "open", "sent_at": 1}]

    async def send(*a, **k):
        sent.append(a)
        return {"sent": True, "group": True, "owner": True}
    monkeypatch.setattr(signal_tracker, "_load", load)
    monkeypatch.setattr(signal_ladder, "send", send)
    assert "Ladder sent" in _run(hh._ladder_text(["CAD/CHF"])) and sent


def test_every_engine_that_posts_a_council_card_sends_its_ladder():
    import inspect
    from routes import autoalert
    from services import session_trader, sniper, zconfluence
    for mod, engine in ((session_trader, "asia-london"), (zconfluence, "z-setup"), (autoalert, "auto-cbdr")):
        src = inspect.getsource(mod)
        i = src.find("signal_ladder.follow(")
        assert i >= 0 and f'"{engine}"' in src[i:i + 400], engine
    assert "signal_ladder.safe_send(" in inspect.getsource(sniper)


def test_follow_drops_empty_targets_and_keys_per_engine(monkeypatch):
    calls = []

    async def safe_send(*a, **k):
        calls.append((a, k))
        return {"sent": True}
    monkeypatch.setattr(signal_ladder, "safe_send", safe_send)
    _run(signal_ladder.follow("GBP/USD", "SELL", 1.30197, 1.30297, [1.30106, 1.29959, None], "asia-london"))
    a, k = calls[0]
    assert a[4] == [1.30106, 1.29959] and k["council"] and k["key"] == "asia-london:GBP/USD:SELL:1.30197"
    assert not _run(signal_ladder.follow("GBP/USD", "SELL", 1.3, 1.31, [None], "z-setup"))["sent"]


def test_ladder_command_finds_any_engine_with_its_own_key(monkeypatch):
    from handlers import hub_handler as hh
    from services import signal_tracker
    sent = []

    async def load():
        return [{"symbol": "GBP/USD", "side": "SELL", "entry": 1.30197, "stop": 1.30297,
                 "targets": [1.30106, 1.29959, 1.2938], "source": "asia-london", "result": "open", "sent_at": 1}]

    async def send(sym, side, e, sl, tps, src, council, key, note=None):
        sent.append((src, key))
        return {"sent": True, "group": True, "owner": True}
    monkeypatch.setattr(signal_tracker, "_load", load)
    monkeypatch.setattr(signal_ladder, "send", send)
    assert "Ladder sent" in _run(hh._ladder_text(["GBPUSD"]))
    assert sent == [("asia-london · council GO", "asia-london:GBP/USD:SELL:1.30197")]


def test_forced_card_ladder_is_not_labelled_council_go(monkeypatch):
    calls = []

    async def safe_send(*a, **k):
        calls.append(a[5])
        return {"sent": True}
    monkeypatch.setattr(signal_ladder, "safe_send", safe_send)
    _run(signal_ladder.follow("EUR/USD", "SELL", 1.09, 1.10, [1.08], "auto-cbdr", council_go=False))
    assert calls == ["auto-cbdr · owner override (council did not pass)"]
