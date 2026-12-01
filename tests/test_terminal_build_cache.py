import asyncio

from routes import terminal


def test_build_is_cached_and_single_flight(monkeypatch):
    calls = []

    async def slow():
        calls.append(1)
        await asyncio.sleep(0.05)
        return {"n": len(calls)}
    monkeypatch.setattr(terminal, "_build", slow)
    monkeypatch.setattr(terminal, "_build_lock", None)

    async def go():
        return await asyncio.gather(*[terminal.build() for _ in range(5)])
    loop = asyncio.new_event_loop()
    try:
        out = loop.run_until_complete(go())
        assert len(calls) == 1 and all(o == {"n": 1} for o in out)
        loop.run_until_complete(terminal.build())
        assert len(calls) == 1                                   # served from the 60 s cache
    finally:
        loop.close()
    monkeypatch.setattr(terminal, "_build_lock", None)
