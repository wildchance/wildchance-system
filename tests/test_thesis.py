import datetime as dt

from services import thesis

TH = thesis.load()["XAUUSD"]


def _b(*rows):
    return [{"d": f"2026-12-{i + 1:02d}", "high": h, "low": lo, "close": c} for i, (h, lo, c) in enumerate(rows)]


def test_seed_thesis_has_levels_and_both_options():
    assert TH["levels"] == {"floor": 3487, "pivot_low": 4084, "pivot_high": 4200, "line": 4340}
    assert {s["side"] for s in TH["scenarios"]} == {"BUY", "SELL"}
    assert TH["macro"]["zones"][0]["key"] == 3243.5


def test_legs_follow_price():
    assert thesis.leg(TH, _b((3700, 3600, 3650)), 3660)["leg"] == "bounce"
    assert thesis.leg(TH, _b((3700, 3600, 3650)), 4150)["leg"] == "decision"
    assert thesis.leg(TH, _b((4120, 3900, 4000), (4000, 3850, 3880)), 3870)["leg"] == "rejected"
    assert thesis.leg(TH, _b((4120, 3900, 4000), (3600, 3450, 3460)), 3450)["leg"] == "final_leg"
    assert thesis.leg(TH, _b((3600, 3400, 3450)), 3440)["leg"] == "early_break"
    assert thesis.leg(TH, _b((4400, 4100, 4380)), 4390)["leg"] == "opt1_confirmed"


def test_bias_combines_thesis_edge_and_spotter():
    lg = thesis.leg(TH, _b((3700, 3600, 3650)), 3660)                 # bounce → short-term BUY
    strong = thesis.combine(lg, {"score": 5}, {"tilt": 0.5, "signals": 2})
    assert strong["bias"] == "BUY" and strong["conviction"] == "strong" and strong["score"] == 4
    mixed = thesis.combine(lg, {"score": -6}, {"tilt": -0.6, "signals": 2})
    assert mixed["bias"] == "NEUTRAL" and mixed["conviction"] == "mixed"


def test_evaluate_marks_scenarios_and_event():
    r = thesis.evaluate("XAUUSD", TH, _b((4120, 3900, 4000), (3600, 3450, 3460)), 3450,
                        today=dt.date(2026, 12, 8))
    st = {s["key"]: s["state"] for s in r["scenarios"]}
    assert st == {"opt2": "confirmed", "opt1": "invalidated", "cycle": "watch"}
    assert next(s for s in r["scenarios"] if s["key"] == "opt2")["next_target"] == 3430.26
    assert "FOMC in 1 day" in r["event"]
    t = thesis.text(r)
    assert "Best bias now: *SELL*" in t and "council GO" in t


def test_owner_ids_fall_back_to_saved_ids(monkeypatch):
    from handlers import hub_handler as hub
    monkeypatch.setattr(hub, "OWNER_CHAT_ID", "")
    monkeypatch.setattr(hub, "_STORED_IDS", {"1992873132"})
    assert hub.owner_ids() == {"1992873132"}
    monkeypatch.setattr(hub, "OWNER_CHAT_ID", "'555', 777")
    assert hub.owner_ids() == {"555", "777"}                 # env wins when set
    monkeypatch.setenv("RENDER_SERVICE_NAME", "wildchance-system")
    monkeypatch.setenv("RENDER_GIT_COMMIT", "abcdef123")
    assert hub.server_tag() == "wildchance-system @abcdef1"


def test_gold_front_future_skips_the_delivery_month():
    import datetime as _dt
    from services import cme_bulletin as cb
    futs = {"NOV26": 3534.7, "DEC26": 3639.6, "JAN27": 3655.3, "FEB27": 3668.5}
    rows = [{"product": "OG", "type": "CALL", "month": "JAN27", "strike": 3650.0, "oi": 100}]
    exp = {("OG", "CALL", "JAN27"): _dt.date(2026, 12, 23)}
    ch = cb.build_chain(rows, exp, futs, _dt.date(2026, 11, 27))
    assert ch["spot"] == 3639.6                                   # DEC26, not the dead NOV26
    assert cb.build_chain(rows, exp, futs, _dt.date(2026, 12, 4)).get("spot") == 3668.5   # Dec in delivery → FEB27


def test_server_without_owner_id_does_not_steal_the_webhook(monkeypatch):
    import asyncio
    from routes import telegram_routes as tr

    class Bot:
        def __init__(self, cur):
            self.cur = cur

        async def get_webhook_info(self):
            return type("I", (), {"url": self.cur})()
    run = asyncio.new_event_loop().run_until_complete
    monkeypatch.setattr(tr, "PINNED_WEBHOOK", "")
    monkeypatch.delenv("OWNER_CHAT_ID", raising=False)
    main = "https://wildchance-system.onrender.com/telegram/webhook"
    assert not run(tr.may_claim_webhook(Bot(main), "https://stray.onrender.com/telegram/webhook"))
    assert run(tr.may_claim_webhook(Bot(""), "https://stray.onrender.com/telegram/webhook"))      # nobody has it
    monkeypatch.setenv("OWNER_CHAT_ID", "1992873132")
    assert run(tr.may_claim_webhook(Bot("https://stray.onrender.com/telegram/webhook"), main))   # main reclaims


def test_dxy_thesis_reads_the_current_leg_and_macro_zone():
    dxy = thesis.load()["DXY"]
    r = thesis.evaluate("DXY", dxy, [{"d": "2026-11-30", "high": 104.3, "low": 103.6, "close": 104.0}], 104.0,
                        today=dt.date(2026, 11, 30))
    assert r["leg"]["leg"] == "bounce" and r["medium_bias"] == "SELL"     # rally into the peak zone, then down
    assert r["macro"]["zones"][0]["pct_away"] == 1.2 and not r["macro"]["zones"][0]["inside"]
    assert "105.21–107.52" in thesis.text(r) and "Checks:" in thesis.text(r)
    assert thesis.leg(dxy, [], 110.5)["leg"] == "opt1_confirmed"            # no peak: thesis wrong


def test_w1_gate_reads_last_completed_week_and_confirms_wave5_buys():
    th = thesis.load()["XAUUSD"]
    bars = [{"d": "2026-11-20", "high": 3700, "low": 3600, "close": 3620},     # wk 47 close below 3,650
            {"d": "2026-11-27", "high": 3670, "low": 3600, "close": 3653.9},   # wk 48 close above
            {"d": "2026-12-01", "high": 3690, "low": 3640, "close": 3600}]     # current week: ignored
    r = thesis.evaluate("XAUUSD", th, bars[-1:], 3600, today=dt.date(2026, 12, 1), gate_bars=bars)
    w1 = next(g for g in r["gates"] if g["tf"] == "W1")
    assert w1["bias"] == "BUY" and w1["close"] == 3653.9 and w1["close_date"] == "2026-11-27"
    assert next(s for s in r["scenarios"] if s["key"] == "opt1")["gate_ok"] is False      # W1 ok, PWH 3,670 not closed above
    mn = next(g for g in r["gates"] if g["tf"] == "MN")
    assert mn["bias"] == "SELL" and r["best"]["votes"]["gates"] == 0      # W1 buys, monthly still below 4,331
    assert "🚦 W1 W1 OB 3,650" in thesis.text(r)
    bars[1]["close"] = 3640.0                                                 # closed below → SELL side
    r2 = thesis.evaluate("XAUUSD", th, bars[-1:], 3600, today=dt.date(2026, 12, 1), gate_bars=bars)
    assert next(s for s in r2["scenarios"] if s["key"] == "opt1")["gate_ok"] is False


def test_pwh_gate_confirms_buys_only_on_a_daily_close_above_last_weeks_high():
    th = thesis.load()["XAUUSD"]
    bars = [{"d": "2026-11-23", "high": 3600, "low": 3430, "close": 3560},
            {"d": "2026-11-27", "high": 3690, "low": 3600, "close": 3653.9},   # PWH = 3,690
            {"d": "2026-11-30", "high": 3700, "low": 3640, "close": 3672},     # Mon close: below PWH
            {"d": "2026-12-01", "high": 3720, "low": 3660, "close": 3710}]     # today (forming): ignored
    r = thesis.evaluate("XAUUSD", th, bars[-1:], 3710, today=dt.date(2026, 12, 1), gate_bars=bars)
    pwh = next(g for g in r["gates"] if g["key"] == "pwh")
    assert pwh["level"] == 3690 and pwh["bias"] == "WAIT" and pwh["close"] == 3672
    assert next(s for s in r["scenarios"] if s["key"] == "opt1")["gate_ok"] is False      # W1 ok, PWH not yet
    r2 = thesis.evaluate("XAUUSD", th, bars[-1:], 3710, today=dt.date(2026, 12, 2), gate_bars=bars)
    assert next(g for g in r2["gates"] if g["key"] == "pwh")["bias"] == "BUY"           # Tue close 3,710 > 3,690
    assert next(s for s in r2["scenarios"] if s["key"] == "opt1")["gate_ok"] is True
