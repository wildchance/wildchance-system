import datetime as dt

from services import yearly_cbdr as yc


def _daily(year, n, start=2000.0, step=10.0):
    d0 = dt.date(year, 1, 2)
    return [(d0 + dt.timedelta(i), start + step * i, start + step * i + 5, start + step * i - 5, start + step * i + step)
            for i in range(n)]


def test_breadcrumbs_only_in_q1_and_scale_with_progress():
    daily = _daily(2027, 25)                               # Jan 2 → Jan 26
    bc = yc.breadcrumbs("XAUUSD", daily, dt.date(2027, 1, 26))
    assert bc["checkpoint"] == "01-31" and bc["low"] == 2000 and bc["high"] == 2250
    st = bc["stats"]
    assert abs(bc["range_med"] - 250 / st["share_med"]) < 1 and bc["range_wide"] >= bc["range_med"]
    assert bc["if_low_holds"]["top_med"] > bc["high"] and bc["if_high_holds"]["bottom_med"] < bc["low"]
    assert yc.breadcrumbs("XAUUSD", daily, dt.date(2027, 4, 2)) is None


def test_breadcrumb_lines_say_provisional():
    bc = yc.breadcrumbs("XAUUSD", _daily(2027, 25), dt.date(2027, 1, 26))
    txt = "\n".join(yc.breadcrumb_lines("XAUUSD", bc))
    assert txt.startswith("🍞 2027 box forming") and "provisional until March" in txt
    assert yc.breadcrumb_lines("XAUUSD", None) == []
