import datetime as dt

from services import ff_history as fh


def test_history_loads_and_covers_2007_to_2025():
    s = fh.status()
    assert s["rows"] > 40000 and set(s["time_src"]) <= {"feed", "inferred", "none"}
    assert fh.covered(dt.date(2020, 3, 6)) and not fh.covered(dt.date(2026, 1, 9))


def test_nfp_lands_on_friday_at_dst_correct_utc():
    # the raw file stamps these 00:00 Tehran = 20:30 UTC the day before; the build must not
    rows = [r for r in fh.load() if r["ccy"] == "USD" and r["event"] == "Non-Farm Employment Change"]
    feb = [r for r in rows if r["date"] == dt.date(2025, 2, 7)][0]
    apr = [r for r in rows if r["date"] == dt.date(2025, 4, 4)][0]
    assert feb["time_utc"].strftime("%H:%M") == "13:30" and apr["time_utc"].strftime("%H:%M") == "12:30"
    assert sum(r["date"].weekday() == 4 for r in rows) / len(rows) > 0.95


def test_news_days_and_events_on():
    red = fh.news_days(("USD",), ("high",))
    assert dt.date(2025, 4, 4) in red
    ev = fh.events_on(dt.date(2025, 4, 4))
    assert any("Non-Farm" in e["event"] for e in ev) and all(e["impact"] == "high" for e in ev)


def test_missing_file_is_empty_not_a_crash(tmp_path):
    assert fh.load(str(tmp_path / "nope.csv.gz")) == []
