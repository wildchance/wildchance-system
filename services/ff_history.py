"""Forex Factory calendar history 2007 → Apr 2025 (research only — never the live calendar).

Built by scripts/ff_history_build.py from the public Hugging Face snapshot. Every row has
the release DATE in its home market; a UTC time only when trustworthy:

    time_src  feed      the time printed in the source
              inferred  source had no time; the event's usual home-market clock time
                        (≥ 80 % consistent), converted with that market's DST
              none      date only (e.g. most FOMC statements) — treat as a whole-day event

"previous_revised" is Forex Factory's revised previous: not point-in-time, don't trade on it.
Forecasts may also have been edited after the fact (see the dataset card) — use for
day-level studies (news day vs not, surprise sign), not tick-precise backtests.
"""

from __future__ import annotations

import csv
import datetime as dt
import gzip
import os
from typing import Dict, Iterable, List, Optional, Set

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data",
                    "ff_history_2007_2025.csv.gz")
FIRST, LAST = dt.date(2007, 1, 1), dt.date(2025, 4, 7)
_cache: Dict[str, List[Dict]] = {}


def load(path: str = PATH) -> List[Dict]:
    if path not in _cache:
        rows: List[Dict] = []
        try:
            with gzip.open(path, "rt", encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    r["date"] = dt.date.fromisoformat(r["date"])
                    r["time_utc"] = (dt.datetime.fromisoformat(r["time_utc"]).replace(tzinfo=dt.timezone.utc)
                                     if r["time_utc"] else None)
                    rows.append(r)
        except FileNotFoundError:
            rows = []
        _cache[path] = rows
    return _cache[path]


def covered(day: dt.date) -> bool:
    """Only answer for days the snapshot covers — outside it, 'no news' would be a lie."""
    return FIRST <= day <= LAST


def events_on(day: dt.date, ccys: Iterable[str] = ("USD",), impact: Iterable[str] = ("high",),
              rows: Optional[List[Dict]] = None) -> List[Dict]:
    cs, im = set(ccys), set(impact)
    return [r for r in (rows if rows is not None else load()) if r["date"] == day and r["ccy"] in cs
            and r["impact"] in im]


def news_days(ccys: Iterable[str] = ("USD",), impact: Iterable[str] = ("high",),
              rows: Optional[List[Dict]] = None) -> Set[dt.date]:
    cs, im = set(ccys), set(impact)
    return {r["date"] for r in (rows if rows is not None else load()) if r["ccy"] in cs and r["impact"] in im}


def status() -> Dict:
    rows = load()
    by_src: Dict[str, int] = {}
    for r in rows:
        by_src[r["time_src"]] = by_src.get(r["time_src"], 0) + 1
    return {"rows": len(rows), "from": FIRST.isoformat(), "to": LAST.isoformat(), "time_src": by_src}
