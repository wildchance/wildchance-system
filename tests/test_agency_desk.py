import asyncio
import datetime as dt

from services import agency_desk as ad, council as cn

NOW = dt.datetime(2026, 12, 1, 12, tzinfo=dt.timezone.utc)


def test_persona_loads_agent_file_and_rules():
    p = ad.persona("checker")
    assert "WILDCHANCE DESK RULES" in p and "Reality" in p and not p.startswith("---")


def test_parse_is_strict():
    assert ad.parse('ok {"bias":"buy","conviction":0.7,"why":"x","risk":"y"}')["bias"] == "BUY"
    assert ad.parse('{"bias":"LONG","conviction":0.7}') is None
    assert ad.parse('{"bias":"SELL","conviction":1.5}') is None
    assert ad.parse("no json here") is None and ad.parse(None) is None


def test_consensus_needs_two_confident_seats_and_no_dissent():
    s = lambda b, c: {"bias": b, "conviction": c}                       # noqa: E731
    assert ad.consensus({"a": s("BUY", .7), "b": s("BUY", .6), "c": s("NEUTRAL", .9)})["bias"] == "BUY"
    assert ad.consensus({"a": s("BUY", .7), "b": s("BUY", .5), "c": None})["bias"] == "NEUTRAL"
    assert ad.consensus({"a": s("SELL", .8), "b": s("SELL", .8), "c": s("BUY", .7)})["bias"] == "NEUTRAL"


def test_vote_agency_only_on_fresh_consensus():
    view = {"t": (NOW - dt.timedelta(hours=2)).isoformat(), "consensus": {"bias": "SELL", "buys": 0, "sells": 2}}
    assert cn.vote_agency(view, "SELL", NOW)["vote"] == 1
    assert cn.vote_agency(view, "BUY", NOW)["vote"] == -1
    stale = {**view, "t": (NOW - dt.timedelta(hours=30)).isoformat()}
    assert cn.vote_agency(stale, "SELL", NOW)["vote"] == 0 and cn.vote_agency(None, "SELL", NOW)["vote"] == 0


def test_shadow_vote_is_recorded_but_never_counts(monkeypatch):
    view = {"t": dt.datetime.now(dt.timezone.utc).isoformat(), "consensus": {"bias": "BUY", "buys": 3, "sells": 0}}

    async def cached(symbol):
        return view
    monkeypatch.setattr(ad, "cached", cached)
    monkeypatch.setattr(ad, "MODE", "shadow")
    c = asyncio.run(cn.convene("EUR/USD", "SELL", yearly={}))
    assert [v["agent"] for v in c["shadow"]] == ["agency"] and c["shadow"][0]["vote"] == -1
    assert "agency" not in [v["agent"] for v in c["votes"]]                # not in GO/HOLD
    assert "👁agency − (shadow)" in cn.summary(c)
    monkeypatch.setattr(ad, "MODE", "live")
    c2 = asyncio.run(cn.convene("EUR/USD", "SELL", yearly={}))
    assert "agency" in [v["agent"] for v in c2["votes"]] and not c2["shadow"]


def test_run_keeps_previous_view_when_ai_is_down(monkeypatch):
    from services import data_store
    store = {"XAUUSD": {"t": "2026-11-30T06:20:00+00:00", "consensus": {"bias": "SELL"}, "seats": {}}}

    async def get(k):
        return dict(store), None

    async def put(k, v):
        store.clear(); store.update(v)

    async def packet(sym):
        return {"symbol": sym}

    async def ask(seat, data):
        return None
    monkeypatch.setattr(data_store, "get", get)
    monkeypatch.setattr(data_store, "put", put)
    monkeypatch.setattr(ad, "packet", packet)
    monkeypatch.setattr(ad, "ask_seat", ask)
    r = asyncio.run(ad.run(["XAUUSD"]))
    assert not r["markets"]["XAUUSD"]["ok"] and store["XAUUSD"]["consensus"]["bias"] == "SELL"


def test_specialist_seat_by_asset_class():
    assert ad.asset_group("XAU/USD") == "metals" and ad.asset_group("BTCUSD") == "crypto"
    assert ad.asset_group("NAS100") == "indices" and ad.asset_group("EURUSD") == "fx"
    assert ad.seats_for("XAUUSD")[-1] == "specialist" and len(ad.seats_for("XAUUSD")) == 4
    assert "precious-metals" in ad.persona("specialist", "XAUUSD") and "DESK RULES" in ad.persona("specialist", "EURUSD")
