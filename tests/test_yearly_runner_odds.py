from services import yearly_cbdr as yc


def test_groups():
    assert yc.odds_group("XAU/USD") == "metals" and yc.odds_group("EURUSD") == "fx"
    assert yc.odds_group("BTC/USD") == "risk" and yc.odds_group("NAS100") == "risk"


def test_runner_odds_uses_the_level_reached_or_below():
    o = yc.runner_odds("XAUUSD", 3.7, "up")                # 3.7 → counts as 3.5 reached
    assert o["from"] == 3.5 and set(o["next"]) == {"4", "4.5"} and o["n"] >= 8
    assert all(0 <= p <= 100 for p in o["next"].values())
    d = yc.runner_odds("EURUSD", -1.2, "down")             # −1.2 → −1 reached
    assert d["from"] == -1 and "-1.5" in d["next"]


def test_runner_odds_none_when_nothing_reached_or_too_thin():
    assert yc.runner_odds("XAUUSD", None) is None
    assert yc.runner_odds("XAUUSD", 9.0, "up") is None       # beyond the table / n < 8


def test_runner_line_in_card_text():
    line = yc.runner_line("XAUUSD", 2025, {"up": 4.0, "down": 0.5})
    assert line.startswith("🏃 2025 runner odds by Dec 2026 (metals") and "reached 4 → 4.5:" in line
    assert yc.runner_line("XAUUSD", 2026, {"up": 1.0, "down": 0.0}) is None


def test_paper_vol_tag_uses_only_prior_days_and_shadow_record_shows():
    import datetime as dt, math
    from services import paper_strats as ps
    d0 = dt.date(2025, 1, 1)
    hist = [{"d": d0 + dt.timedelta(i), "c": 100 * math.exp(0.001 * i + (0.02 if i % 2 else 0) * (i > 250))}
            for i in range(300)]
    t = [{"opened": (d0 + dt.timedelta(200)).isoformat() + "T03:00:00"},
         {"opened": (d0 + dt.timedelta(299)).isoformat() + "T03:00:00"}]
    ps.tag_vol(t, hist)
    assert t[0]["vol"] != "HIGH" and t[1]["vol"] in ("HIGH", "EXTREME")   # jump after day 250 only seen later
    st = {"gold_london_bo": {"since": "x", "open_ids": [], "closed": [
        {"pnl_pct": 0.5, "vol": "HIGH"}, {"pnl_pct": -0.2, "vol": "NORMAL"}]}}
    txt = ps.text(st)
    assert "HIGH-vol only (shadow): 1 closed · 100% win" in txt
