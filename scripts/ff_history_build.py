"""Build data/ff_history_2007_2025.csv.gz from the public Hugging Face Forex Factory snapshot.

Source: huggingface.co/datasets/Ehsanrs2/Forex_Factory_Calendar (forex_factory_cache.csv,
2007-01-01 → 2025-04-07, timestamps in Asia/Tehran with their offset). Private research use.

What the raw file gets wrong, and what this does about it:
  * ~30 % of rows have NO release time — stamped 00:00 Tehran (incl. most NFP and CPI).
    Read naively they land at 19:30/20:30 UTC on the PREVIOUS day. Here they keep their
    Tehran date (= the release date for every market from Europe to the Americas) and get
    a time only when the same event's home-market clock time is consistent in the rows that
    have one (≥ 80 % of ≥ 5 timed rows, e.g. NFP 08:30 New York → DST-correct UTC).
    time_src = feed | inferred | none.
  * "Previous" is Forex Factory's REVISED previous — never use it as a point-in-time value.
  * 23:59:59 rows are all-day items (bank holidays): impact = holiday, no time.
  * Low-impact rows and the long Detail text are dropped to keep the file small.

Usage: python scripts/ff_history_build.py <forex_factory_cache.csv>
"""

from __future__ import annotations

import csv
import gzip
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

OUT = "data/ff_history_2007_2025.csv.gz"
HOME = {"USD": "America/New_York", "EUR": "Europe/Berlin", "GBP": "Europe/London", "JPY": "Asia/Tokyo",
        "AUD": "Australia/Sydney", "CAD": "America/Toronto", "NZD": "Pacific/Auckland",
        "CNY": "Asia/Shanghai", "CHF": "Europe/Zurich"}
IMPACT = {"High Impact Expected": "high", "Medium Impact Expected": "medium", "Non-Economic": "holiday"}


def main(src: str, out: str = OUT) -> None:
    rows = list(csv.DictReader(open(src, encoding="utf-8")))
    timed: dict = defaultdict(list)                       # (ccy, event) → home clock times seen
    for r in rows:
        hm = r["DateTime"][11:19]
        if r["Currency"] in HOME and hm not in ("00:00:00", "23:59:59"):
            t = datetime.fromisoformat(r["DateTime"]).astimezone(ZoneInfo(HOME[r["Currency"]]))
            timed[(r["Currency"], r["Event"])].append(t.strftime("%H:%M"))
    usual = {}
    for k, v in timed.items():
        hm, n = Counter(v).most_common(1)[0]
        if len(v) >= 5 and n / len(v) >= 0.8:
            usual[k] = hm
    stats, out_rows = Counter(), []
    for r in rows:
        imp = IMPACT.get(r["Impact"])
        if not imp:
            continue
        day, hm = r["DateTime"][:10], r["DateTime"][11:19]
        utc, src_ = "", "none"
        if imp != "holiday" and hm != "00:00:00" and hm != "23:59:59":
            utc, src_ = datetime.fromisoformat(r["DateTime"]).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M"), "feed"
        elif imp != "holiday" and (r["Currency"], r["Event"]) in usual:
            h, m = map(int, usual[(r["Currency"], r["Event"])].split(":"))
            local = datetime.fromisoformat(day).replace(hour=h, minute=m, tzinfo=ZoneInfo(HOME[r["Currency"]]))
            utc, src_ = local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M"), "inferred"
        if src_ == "feed" and r["Currency"] in HOME:        # date = the release date in its home market
            day = datetime.fromisoformat(r["DateTime"]).astimezone(ZoneInfo(HOME[r["Currency"]])).strftime("%Y-%m-%d")
        stats[(imp, src_)] += 1
        out_rows.append([day, utc, src_, r["Currency"], imp, r["Event"], r["Actual"], r["Forecast"], r["Previous"]])
    with gzip.open(out, "wt", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "time_utc", "time_src", "ccy", "impact", "event", "actual", "forecast", "previous_revised"])
        w.writerows(out_rows)
    print(f"{len(out_rows)} rows → {out}")
    for k in sorted(stats):
        print(f"  {k[0]:8} {k[1]:9} {stats[k]}")


if __name__ == "__main__":
    main(sys.argv[1], *(sys.argv[2:3]))
