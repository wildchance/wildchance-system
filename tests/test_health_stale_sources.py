import time

from services import data_feeds as df, errors


def test_old_failures_are_not_reported_as_failing_now():
    now = time.time()
    srcs = {"tiingo": {"score": 0.1, "last_fail": now - 4 * 86400, "last_err": "HTTP 400: start date"},  # fixed days ago
            "marketaux": {"score": 0.2, "last_fail": now - 3600, "last_err": "ReadTimeout"},
            "yahoo": {"score": 0.9, "last_fail": now - 60}}
    assert df.failing_now(srcs, now) == ["marketaux"]


def test_record_stamps_the_failure_time(monkeypatch):
    monkeypatch.setattr(df, "_health", {})
    df.record("x", False, err="boom")
    assert df._health["x"]["last_fail"] > 0 and df._health["x"]["last_err"] == "boom"


def test_blocked_sources_are_listed_as_expected():
    txt = errors.digest_text("2026-12-01", {}, ["stooq", "dukascopy", "marketaux"])
    assert "Blocked as expected: stooq, dukascopy" in txt and "• marketaux" in txt


def test_fred_parse_and_legacy_sources_off():
    bars = df.parse_fred("DATE,DEXUSEU\n2026-11-27,1.0880\n2026-11-28,.\n2026-11-30,1.0891\n")
    assert [b[0].isoformat() for b in bars] == ["2026-11-27", "2026-11-30"] and bars[1][4] == 1.0891
    assert "stooq" not in df.DAILY_SOURCES and "dukascopy" not in df.DAILY_SOURCES
    assert list(df.DAILY_SOURCES)[0] == "broker" and "fred" in df.DAILY_SOURCES
