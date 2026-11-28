import asyncio
import random

import pytest

from services import council
from services import signal_lab as sl


def _bars(n_mk=12, days=320, seed=7):
    """Mean-reverting markets: tomorrow's return ≈ −0.12 × today's + noise (a realistic edge)."""
    rnd = random.Random(seed)
    bars = {}
    for j in range(n_mk):
        px, prev, rows = 100.0 + j, 0.0, []          # open = previous close (no gaps)
        for d in range(days):
            r = -0.12 * prev + rnd.gauss(0, 0.01)
            op = px
            px *= 1 + r
            prev = r
            rows.append({"d": f"2025-{1 + d // 28:02d}-{1 + d % 28:02d}" if d < 336 else str(d),
                         "open": op, "high": max(op, px) * 1.002, "low": min(op, px) * 0.998, "close": px})
        bars[f"M{j}"] = rows
    return bars


@pytest.fixture
def fields():
    return sl.build_panel(_bars())[2]


def test_python_is_never_executed(fields):
    for bad in ("__import__('os').system('x')", "close.__class__", "open(1)", "[1,2]",
                "lambda: 1", "close if 1 else 2", "ts_mean(close, 999)", "eval('1')"):
        with pytest.raises(sl.FormulaError):
            sl.evaluate(bad, fields)


def test_grammar_shapes(fields):
    v = sl.evaluate("rank(ts_zscore(ret, 10)) - demean(ts_return(close, 5)) * 2", fields)
    assert len(v) == len(fields["close"]) and len(v[0]) == 12
    assert v[0][0] is None and v[-1][0] is not None


def test_true_signal_accepted_noise_rejected(fields):
    good = sl.score("-ret", fields)
    assert good["accepted"] and good["direction"] == 1 and good["oos"]["ic"] > 0.1
    inverted = sl.score("ret", fields)
    assert inverted["accepted"] and inverted["direction"] == -1
    assert not sl.score("ts_mean(range / close, 20)", fields)["accepted"]
    assert "error" in sl.score("volume", fields)


def test_ai_loop_feeds_back_and_saves(monkeypatch):
    saved = {}

    async def fake_panel():
        return sl.build_panel(_bars())

    async def fake_save(new, theme, fields=None):
        saved["new"] = new
        return len(new)
    monkeypatch.setattr(sl, "panel", fake_panel)
    monkeypatch.setattr(sl, "save", fake_save)

    async def own_count(n):
        return n
    monkeypatch.setattr(sl, "count_trials", own_count)
    calls = []

    async def ask(msgs):
        calls.append(msgs[-1]["content"])
        if len(calls) == 1:
            return '[{"name":"bad","formula":"close.x","idea":"oops"},{"name":"mom","formula":"ret","idea":"m"}]'
        return '```json\n{"signals": [{"name":"rev","formula":"-delta(close, 1) / close","idea":"fade"}]}\n```'
    r = asyncio.new_event_loop().run_until_complete(sl.run("reversion", rounds=2, ask=ask))
    assert r["ok"] and r["ai_tried"] == 3 and r["tried"] == 3 + len(sl.STARTERS) and r["ai_note"] is None
    assert "REJECTED" in calls[1] and "accepted" in calls[1]        # round 2 got the scores
    got = {s["formula"] for s in saved["new"]}
    assert {"ret", "-ret", "-delta(close, 1) / close"} <= got      # AI ideas + the 1-day-reversal starter


def test_starters_alone_when_ai_is_silent(monkeypatch):
    async def fake_panel():
        return sl.build_panel(_bars())

    async def fake_save(new, theme, fields=None):
        return len(new)

    async def silent(msgs):
        return None
    monkeypatch.setattr(sl, "panel", fake_panel)
    monkeypatch.setattr(sl, "save", fake_save)

    async def own_count(n):
        return n
    monkeypatch.setattr(sl, "count_trials", own_count)
    r = asyncio.new_event_loop().run_until_complete(sl.run("x", ask=silent))
    assert r["tried"] == len(sl.STARTERS) and r["ai_tried"] == 0 and "no reply" in r["ai_note"]
    assert any(a["formula"] == "-ret" for a in r["accepted"])     # the planted edge is still found


def test_spotter_tilt_and_vote(fields):
    syms = [f"M{j}" for j in range(12)]
    t = sl.tilt_from([{"formula": "-ret", "direction": 1}], fields, syms)
    assert set(t) == set(syms) and all(v["signals"] == 1 for v in t.values())
    assert {v["tilt"] for v in t.values()} <= {-1.0, 0.0, 1.0}
    assert council.vote_spotter({"tilt": 0.6, "signals": 3}, "BUY")["vote"] == 1
    assert council.vote_spotter({"tilt": 0.6, "signals": 3}, "SELL")["vote"] == -1
    assert council.vote_spotter({"tilt": 0.1, "signals": 3}, "BUY")["vote"] == 0
    assert council.vote_spotter(None, "BUY")["vote"] == 0


def test_lab_text_summarises_run_signals_and_lean():
    from handlers.hub_handler import lab_text
    sigs = [{"name": "rev", "formula": "-ret", "oos": {"ic": 0.08}}]
    t = lab_text(sigs, {"XAUUSD": {"tilt": 0.6, "signals": 1}, "EURUSD": {"tilt": 0.0, "signals": 1}},
                 {"running": False, "theme": "mr", "result": {"ok": True, "tried": 10, "accepted": sigs}})
    assert "tried 10, accepted 1" in t and "-ret" in t and "XAUUSD BUY +0.60" in t and "EURUSD" not in t
    assert "/lab run" in t


def test_too_good_to_be_true_ic_is_rejected():
    r = {"in": {"ic": 0.31, "t": 9.0}, "oos": {"ic": 0.29, "t": 5.0}}
    assert sl.judge(r) == (False, 0) and "artifact" in r["suspect"]
    ok = {"in": {"ic": 0.06, "t": 3.0}, "oos": {"ic": 0.05, "t": 2.0}}
    assert sl.judge(ok) == (True, 1)


def test_stale_close_artifact_disappears_with_open_to_open_returns():
    """A feed whose 'close' is snapped mid-bar (high/low keep running) makes close-location look
    like a 0.3-IC edge on close-to-close returns; the next-open → open return removes it."""
    rnd = random.Random(3)
    bars = {}
    for j in range(12):
        true_px, rows = 100.0 + j, []
        for d in range(320):
            op = true_px
            path = [op]
            for _ in range(8):
                path.append(path[-1] * (1 + rnd.gauss(0, 0.004)))
            snap = path[5]                                # stale "close" before the bar ended
            true_px = path[-1]
            rows.append({"d": f"{2025 + d // 336}-{1 + (d % 336) // 28:02d}-{1 + d % 28:02d}",
                         "open": op, "high": max(path), "low": min(path), "close": snap})
        bars[f"M{j}"] = rows
    f = sl.build_panel(bars)[2]
    sig = sl.evaluate("-(close - low) / (high - low)", f)
    leak = [v for v in sl.daily_ic(sig, sl.forward_returns(f["close"])) if v is not None]
    clean = [v for v in sl.daily_ic(sig, sl.forward_open_returns(f["open"])) if v is not None]
    assert sum(leak) / len(leak) > 0.15 and abs(sum(clean) / len(clean)) < 0.05
    assert not sl.score("-(close - low) / (high - low)", f)["accepted"]


def test_same_idea_written_three_ways_counts_once(fields):
    sigs = [{"formula": f, "direction": 1, "oos": {"ic": 0.07}} for f in ("-ret", "-rank(ret)", "-demean(ret)")]
    sigs.append({"formula": "ts_return(close, 20)", "direction": 1, "oos": {"ic": 0.03}})
    kept = sl.dedupe(sigs, fields)
    assert [k["formula"] for k in kept] == ["-ret", "ts_return(close, 20)"]
    t = sl.tilt_from(sigs, fields, [f"M{j}" for j in range(12)])
    assert all(v["signals"] <= 2 for v in t.values())                 # 2 distinct ideas, not 4 votes


def test_deflated_sharpe_matches_the_skill_table():
    # E[max SR] under the null ≈ 2.5 × sr_std at 100 trials: an IR exactly there is a coin flip
    from statistics import NormalDist
    g = 0.5772156649
    nd = NormalDist()
    e_max = (1 - g) * nd.inv_cdf(1 - 1 / 100) + g * nd.inv_cdf(1 - 1 / (100 * 2.718281828))
    assert 2.4 < e_max < 2.6
    assert abs(sl.deflated_sharpe(e_max * 0.05, 100, 0.05, 500) - 0.5) < 0.01
    assert sl.deflated_sharpe(0.30, 100, 0.05, 500) > 0.95          # real edge survives 100 tries
    assert sl.deflated_sharpe(0.12, 100, 0.05, 500) < 0.80          # "best of 100" noise does not


def test_apply_dsr_demotes_lucky_passes():
    tried = [{"formula": f"f{i}", "in": {"ir": 0.05 * (i % 3), "days": 300}, "accepted": False} for i in range(30)]
    tried.append({"formula": "lucky", "in": {"ir": 0.13, "days": 300}, "accepted": True, "direction": 1})
    tried.append({"formula": "real", "in": {"ir": 0.35, "days": 300}, "accepted": True, "direction": 1})
    sl.apply_dsr(tried, 500)
    by = {t["formula"]: t for t in tried}
    assert not by["lucky"]["accepted"] and "likely luck" in by["lucky"]["deflated"]
    assert by["real"]["accepted"] and by["real"]["dsr"] >= 0.95


def test_worldquant_operators(fields):
    assert sl.evaluate("decay_linear(ret, 5)", fields)[-1][0] is not None
    am = sl.evaluate("ts_argmax(close, 5)", fields)[-1]
    assert all(v is None or 0 <= v <= 1 for v in am)
    assert sl.evaluate("spow(ret, 2)", fields)[-1][0] is not None
    sc = sl.evaluate("scale(ret)", fields)[-1]
    assert abs(sum(abs(v) for v in sc if v is not None) - 1) < 1e-9
    assert sl.evaluate("ts_cov(ret, ret, 10)", fields)[-1][0] >= 0
    vw = sl.evaluate("vwap", fields)[-1][0]
    assert fields["low"][-1][0] <= vw <= fields["high"][-1][0]
    import pytest
    with pytest.raises(sl.FormulaError):
        sl.evaluate("spow(ret, close)", fields)


def test_published_libraries_all_evaluate(fields):
    from services import alpha_library as al
    assert len(al.WQ101) >= 25 and len(al.ALPHA158) == 9 + 15 * 5
    vol = [[None if v is None else 1000.0 + j for j, v in enumerate(r)] for r in fields["close"]]
    f = {**fields, "volume": vol}
    for x in al.LIBRARIES["alphas"]:
        sl.evaluate(x["formula"], f)                          # no FormulaError


def test_library_mode_runs_without_ai(monkeypatch):
    async def fake_panel():
        return sl.build_panel(_bars())

    async def fake_save(new, theme, fields=None):
        return len(new)

    async def own_count(n):
        return n
    monkeypatch.setattr(sl, "panel", fake_panel)
    monkeypatch.setattr(sl, "save", fake_save)
    monkeypatch.setattr(sl, "count_trials", own_count)

    async def empty():
        return []
    monkeypatch.setattr(sl, "load", empty)
    asked = []

    async def ask(m):
        asked.append(m)
        return None
    from services import alpha_library as al
    r = asyncio.new_event_loop().run_until_complete(sl.run("alpha101", ask=ask))
    assert r["library"] == len(al.WQ101) and r["tried"] == len(al.WQ101) + len(sl.STARTERS) and not asked
