import asyncio
import datetime as dt

from services import data_store, flash_card as fc


def _run(c):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(c)
    finally:
        loop.close()


def test_tracker_and_sniper_resolver_post_the_same_tp1_only_once(monkeypatch):
    store = {}

    async def get(k):
        return store.get(k), None

    async def put(k, v):
        store[k] = v
    monkeypatch.setattr(data_store, "get", get)
    monkeypatch.setattr(data_store, "put", put)
    sent = []

    class R:
        status_code = 200

    class C:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, data=None, files=None):
            sent.append(data["caption"])
            return R()
    import httpx
    from services import telegram_service
    monkeypatch.setattr(httpx, "AsyncClient", C)
    monkeypatch.setattr(telegram_service, "BOT_TOKEN", "t")
    monkeypatch.setattr(telegram_service, "CHAT_ID", "group")
    monkeypatch.setattr(fc, "_copy_to_owner", lambda *a, **k: asyncio.sleep(0, result=True))
    t1 = dt.datetime(2026, 12, 4, 1, 10, tzinfo=dt.timezone.utc)
    a = _run(fc.post("USD/JPY", "BUY", 160.947, 161.814, t1, key="sig:abc:tp1"))          # signal tracker
    b = _run(fc.post("USD/JPY", "BUY", 160.947, 161.814, t1 + dt.timedelta(hours=5)))       # sniper resolver
    assert a["sent"] and not b["sent"] and "another path" in b["reason"] and len(sent) == 1
    c = _run(fc.post("USD/JPY", "BUY", 160.947, 162.681, t1 + dt.timedelta(hours=6), key="sig:abc:tp2"))
    assert c["sent"] and len(sent) == 2                                                     # TP2 is its own card
