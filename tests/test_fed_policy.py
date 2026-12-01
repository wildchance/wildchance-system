import datetime as dt

from services import fed_policy as fp

DECS = [{"date": "2026-06-17", "rate": 3.75}, {"date": "2026-07-29", "rate": 3.75},
        {"date": "2026-09-16", "rate": 4.0}, {"date": "2026-10-28", "rate": 4.0}]


def test_last_change_and_window():
    ch = fp.last_change(DECS, dt.date(2026, 12, 2))
    assert ch["date"] == "2026-09-16" and ch["dir"] == 1 and ch["days_ago"] == 77 and ch["active_until"] == "2026-12-15"
    gap = [{"date": "2025-03-19", "rate": 4.5}, {"date": "2026-07-29", "rate": 3.75}]
    assert fp.last_change(gap, dt.date(2026, 8, 1)) is None          # change across a data gap: not dated


def test_with_against_calm_per_pair_direction():
    t = dt.date(2026, 12, 2)
    assert fp.tag("EUR/USD", True, t, DECS)["state"] == "against"    # EUR/USD up = USD weaker vs a hike
    assert fp.tag("EUR/USD", False, t, DECS)["state"] == "with"
    assert fp.tag("USD/JPY", True, t, DECS)["state"] == "with" and fp.tag("USD/JPY", True, t, DECS)["pct"] == 42
    assert fp.tag("USD/JPY", True, dt.date(2026, 12, 20), DECS)["state"] == "calm"   # window over
    assert fp.tag("XAU/USD", True, t, DECS) is None and fp.tag("EUR/GBP", True, t, DECS) is None


def test_card_lines_flag_the_against_side():
    import services.fed_policy as m
    orig = m.decisions
    m.decisions = lambda: DECS
    try:
        lines = fp.card_lines("EUR/USD", dt.date(2026, 12, 2))
    finally:
        m.decisions = orig
    assert len(lines) == 2 and "AGAINST" in lines[0] and "⚠️" in lines[0] and "27 %" in lines[0]
