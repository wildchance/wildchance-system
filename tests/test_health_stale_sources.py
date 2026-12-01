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
