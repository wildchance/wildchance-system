import asyncio


def _run(c):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(c)
    finally:
        loop.close()


def test_cme_refusal_pauses_downloads(monkeypatch):
    import httpx
    from services import cme_bulletin as cb
    calls = []

    class R:
        status_code = 403
        content = b"denied"

    class C:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url):
            calls.append(url)
            return R()
    monkeypatch.setattr(httpx, "AsyncClient", C)
    monkeypatch.setattr(cb, "_blocked", {"until": 0.0})
    assert _run(cb._fetch_pdf("https://x/a.pdf")) is None
    assert _run(cb._fetch_pdf("https://x/b.pdf")) is None and calls == ["https://x/a.pdf"]   # second one skipped


def test_agency_seats_answer_side_by_side(monkeypatch):
    from services import agency_desk as ad, data_store
    store = {}

    async def get(k):
        return store.get(k), None

    async def put(k, v):
        store[k] = v
    started = []

    async def ask(seat, data):
        started.append(seat)
        await asyncio.sleep(0.05)
        return {"bias": "BUY", "conviction": 0.7}

    async def packet(sym):
        return {"price": 1.0}
    monkeypatch.setattr(data_store, "get", get)
    monkeypatch.setattr(data_store, "put", put)
    monkeypatch.setattr(ad, "ask_seat", ask)
    monkeypatch.setattr(ad, "packet", packet)
    import time
    t0 = time.time()
    _run(ad.run(symbols=["EUR/USD"]))
    assert len(started) >= 3 and time.time() - t0 < 0.05 * len(started)      # not one after another
