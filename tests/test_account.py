import asyncio
import datetime as dt

from services import account as acct


def test_risk_usd_on_25k():
    assert acct.risk_usd(25000, 0.5) == 125.0


def test_guard_brake_and_heat():
    g = acct.guard(25000, 25000, 0, 0.5)
    assert g["mult"] == 1 and g["risk_pct"] == 0.5 and not g["block"]
    dd = acct.guard(23900, 25000, 0, 0.5)                       # −4.4 % from peak → brake
    assert dd["brake"] and dd["risk_pct"] == 0.25
    full = acct.guard(25000, 25000, 4, 0.5)                     # 4 × 0.5 % = 2 % used
    assert full["block"] and full["heat_left_pct"] == 0
    part = acct.guard(25000, 25000, 3, 0.5)
    assert not part["block"] and part["risk_pct"] == 0.5


def test_gate_applies_heat_block(monkeypatch):
    from routes import bridge
    from services import council_gate, econ_calendar, data_store

    async def check(pair, side, *a, **k):
        return {"pass": True, "verdict": "GO", "risk_pct": 0.8, "for": 5, "against": 0}

    async def noop():
        return None

    async def get(k):
        return {"777": 26000.0}, None
    monkeypatch.setattr(council_gate, "check", check)
    monkeypatch.setattr(econ_calendar, "ensure_loaded", noop)
    monkeypatch.setattr(econ_calendar, "blackout", lambda pair: None)
    monkeypatch.setattr(data_store, "get", get)
    bridge._gate_cache.clear()
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    bridge._accounts.clear()
    bridge._accounts["777"] = {"login": 777, "equity": 24900.0, "balance": 25000, "open_positions": 1, "received_utc": now}
    v = asyncio.run(bridge.gate_verdict("EURUSD", "BUY"))
    assert v["allow"] and v["risk_pct"] == 0.25 and "DD brake" in v["reason"]   # 4.2 % below the 26k peak
    bridge._gate_cache.clear()
    bridge._accounts["777"].update(open_positions=4, equity=26000.0)
    v2 = asyncio.run(bridge.gate_verdict("EURUSD", "SELL"))
    assert not v2["allow"] and v2["reason"].startswith("HEAT")
    bridge._accounts.clear()


def test_rr_audit_flags_and_weekly():
    from services import rr_audit
    a = rr_audit.audit("XAUUSD", "BUY", 4000, 3980, [4012, 4050], week={"up_reach": 4040, "down_reach": 3950},
                       acct={"risk_usd": 125.0, "block": None, "brake": False})
    assert a["r"] == [0.6, 2.5] and "TP1 only 0.6R" in a["flags"] and "$125" in a["line"]
    b = rr_audit.audit("XAUUSD", "SELL", 4000, 4020, [3970, 3940], week={"up_reach": 4040, "down_reach": 3980})
    assert "TP1 beyond the week's expected low 3980" in b["flags"]
    ok = rr_audit.audit("EURUSD", "BUY", 1.1, 1.099, [1.1015, 1.103])
    assert ok["ok"] and ok["line"].endswith("✅")
    now = 1_800_000_000
    rows = [{"result": "win", "closed_at": now - 100, "side": "BUY", "entry": 100, "stop": 99, "targets": [101.5, 103],
             "hits": [{"tp": 1}], "source": "z-setup", "filled": True},
            {"result": "loss", "closed_at": now - 100, "side": "BUY", "entry": 100, "stop": 99, "targets": [101.5],
             "hits": [], "source": "z-setup", "filled": True}]
    w = rr_audit.weekly(rows, 28, now)["z-setup"]
    assert w["n"] == 2 and w["tp1_hit_pct"] == 50 and w["plan_tp1_r"] == 1.5 and w["banked_r"] == -0.12


def test_reset_peak(monkeypatch):
    from routes import bridge
    from services import data_store
    store = {"account_peak": {"9": 30000.0}}

    async def get(k):
        return store.get(k), None

    async def put(k, v):
        store[k] = v
    monkeypatch.setattr(data_store, "get", get)
    monkeypatch.setattr(data_store, "put", put)
    bridge._accounts.clear()
    bridge._accounts["9"] = {"login": 9, "equity": 25000.0, "open_positions": 0,
                             "received_utc": dt.datetime.now(dt.timezone.utc).isoformat()}
    assert asyncio.run(acct.reset_peak())["peak"] == 25000.0 and store["account_peak"]["9"] == 25000.0
    assert not asyncio.run(acct.status())["brake"]
    bridge._accounts.clear()
