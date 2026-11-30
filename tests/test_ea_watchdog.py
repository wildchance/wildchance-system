import datetime as dt

from services import ea_watchdog as w

UTC = dt.timezone.utc


def test_market_hours():
    assert w.market_open(dt.datetime(2026, 11, 30, 10, tzinfo=UTC))          # Monday
    assert not w.market_open(dt.datetime(2026, 12, 5, 12, tzinfo=UTC))       # Saturday
    assert not w.market_open(dt.datetime(2026, 12, 4, 21, 30, tzinfo=UTC))   # Friday after 21:00
    assert not w.market_open(dt.datetime(2026, 12, 6, 20, tzinfo=UTC))       # Sunday before 22:00
    assert w.market_open(dt.datetime(2026, 12, 6, 22, 30, tzinfo=UTC))


def test_offline_once_then_back_online():
    st = {}
    now = dt.datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
    ok = w.assess(now, now - dt.timedelta(minutes=20), now - dt.timedelta(minutes=1), st)
    assert ok is None and not st.get("down")
    cut = w.assess(now + dt.timedelta(hours=1), now - dt.timedelta(minutes=20), now - dt.timedelta(minutes=1), st)
    assert cut and "EA OFFLINE" in cut and "broker stop" in cut and st["down"]
    assert w.assess(now + dt.timedelta(hours=2), None, now, st) is None         # still down: no repeat
    back = w.assess(now + dt.timedelta(hours=3), None, now + dt.timedelta(hours=3), st)
    assert back and back.startswith("🔌 EA back online") and not st["down"]


def test_weekend_silence_is_not_offline():
    st = {}
    sat = dt.datetime(2026, 12, 5, 12, tzinfo=UTC)
    assert w.assess(sat, sat - dt.timedelta(hours=15), None, st) is None and not st.get("down")


def test_h1_bar_open_time_alone_is_not_a_false_alarm():
    st = {}
    now = dt.datetime(2026, 11, 30, 10, 50, tzinfo=UTC)
    assert w.assess(now, now - dt.timedelta(minutes=50), None, st) is None     # bar opened 09:00, pushed 10:00
