from services import stats_pack as sp


def test_journal_lines_warn_on_small_samples_and_show_drawdown():
    s = {"trades": 4, "win_rate_pct": 50.0, "profit_factor": 1.5, "expectancy": 2.5, "net": 10.0,
         "avg_win": 15.0, "avg_loss": -10.0, "max_win_streak": 1, "max_loss_streak": 2,
         "equity_curve": [{"equity": 15}, {"equity": 5}, {"equity": -5}, {"equity": 10}],
         "by_symbol": {"XAUUSD": {"net": 20, "wins": 2, "losses": 0}, "EURUSD": {"net": -10, "wins": 0, "losses": 2}}}
    t = "\n".join(sp.journal_lines(s, "all time"))
    assert "max DD -20.00" in t and "too few to judge" in t and "XAUUSD +20" in t
    assert sp.journal_lines({"trades": 0}, "30 d") == ["📒 EA trades (30 d): none closed yet"]


def test_agent_and_gate_verdicts():
    a = "\n".join(sp.agent_lines({"elliott": {"accuracy": 0.7, "n": 20, "muted": False},
                                  "vix": {"accuracy": 0.35, "n": 12, "muted": True},
                                  "orderflow": {"accuracy": 0.6, "n": 3, "muted": False}}))
    assert a.index("elliott") < a.index("orderflow") < a.index("vix") and "muted" in a and "small n" in a
    g = "\n".join(sp.gate_lines({"ENTERED": {"n": 20, "tp1_rate": 0.5}, "COUNCIL": {"n": 15, "tp1_rate": 0.3},
                                 "CHOP-TRAP": {"n": 12, "tp1_rate": 0.7}, "SPREAD": {"n": 3, "tp1_rate": 0.9}}))
    assert "COUNCIL: 15 · TP1 first 30% ✅ saving you" in g and "CHOP-TRAP: 12 · TP1 first 70% ❌ costing you" in g
    assert "SPREAD: 3 · TP1 first 90%" in g and "SPREAD: 3 · TP1 first 90% " not in g
