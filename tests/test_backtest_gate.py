import asyncio

from services import backtest as bt


def _res(n, e):
    return {"ok": True, "trades": n, "expectancy_r": e, "max_drawdown_r": 12.0, "to": "2026-11-27"}


def test_verdict_blocks_only_proven_negative():
    assert not bt.verdict(_res(263, -0.004), 100)["allow"]          # USD/CAD-like: blocked
    assert bt.verdict(_res(203, 0.17), 100)["allow"]                # EUR/USD: allowed
    assert bt.verdict(_res(17, -0.48), 100)["allow"]                # gold z: too thin to judge
    assert bt.verdict(_res(250, 0.0), 100)["allow"]                 # flat is not negative
    assert bt.verdict(None)["allow"] and bt.verdict({"ok": False})["allow"]


def test_allowed_reads_the_store_and_fails_open(monkeypatch):
    async def neg(engine, symbol):
        return _res(254, -0.02)

    async def boom(engine, symbol):
        raise RuntimeError("db down")
    monkeypatch.setattr(bt, "GATE_ON", True)
    monkeypatch.setattr(bt, "edge", neg)
    v = asyncio.run(bt.allowed("z", "GBP/JPY"))
    assert not v["allow"] and "negative" in v["reason"]
    monkeypatch.setattr(bt, "edge", boom)
    assert asyncio.run(bt.allowed("z", "GBP/JPY"))["allow"]
    monkeypatch.setattr(bt, "GATE_ON", False)
    monkeypatch.setattr(bt, "edge", neg)
    assert asyncio.run(bt.allowed("z", "GBP/JPY"))["allow"]
