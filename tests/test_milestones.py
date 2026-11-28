from services import milestones as ms


def test_roadmap_file_is_ordered_and_skills_exist():
    import os
    m = ms.load()
    assert [x["id"] for x in m][:3] == ["M0", "M1", "M2"] and m[-1]["id"] == "M10"
    skills = [u for x in m for u in x["unlocks"] if " " not in u and "→" not in u]   # features have spaces
    assert {"ea-port", "paper-to-live", "strategy-portfolio", "regime-router"} <= set(skills)
    for u in skills:
        assert os.path.exists(f".claude/skills/{u}/SKILL.md"), u


def test_auto_progress_and_order():
    m = ms.load()
    st = ms.evaluate(m, {"ea_trades": 10, "labels": 60}, [])
    assert st[0]["achieved"] and not st[1]["achieved"] and st[1]["progress"] == 75
    assert "EA trades 10 / ≥ 20" in st[1]["missing"]
    assert ms.unlocked(st) == ["thesis-intake", "backtest-first", "reaudit", "incident-response"]
    good = {"ea_trades": 35, "labels": 80, "pf": 1.4, "max_dd_pct": 4.0, "gold_weekly_trades": 31, "gold_weekly_pf": 2.0}
    st = ms.evaluate(m, good, ["M4"])
    assert [s["achieved"] for s in st[:6]] == [True, True, True, True, True, False]
    assert ms.is_unlocked(st, "trade-postmortem") and ms.is_unlocked(st, "weekly-review")
    st = ms.evaluate(m, {**good, "max_dd_pct": 7.5}, ["M4"])
    assert not st[2]["achieved"] and not st[4]["achieved"]        # in order: M2 failing blocks M4


def test_text():
    t = ms.text(ms.evaluate(ms.load(), {}, []))
    assert "10-year roadmap" in t and "▶️ M1" in t and "🔒 M2" in t
