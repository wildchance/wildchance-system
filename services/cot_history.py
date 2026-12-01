"""COT history 2006→ (owner's statements: EUR GBP JPY CHF CAD AUD NZD, gold, silver, crude).

The COT index places this week's net position inside its own 3-year range: 100 = the most long
in 3 years, 0 = the most short. Speculators (non-commercial / leveraged funds) at an extreme are
crowded; commercials at an extreme are the hedgers' view. Research / context only — any rule built
on it is backtested first (point-in-time: a report dated Tuesday is public on Friday).
"""
import csv
import gzip
import os
from typing import Dict, List, Optional

GZ = os.path.join(os.path.dirname(__file__), "..", "data", "cot_history.csv.gz")
NAMES = {"EUR": "Euro", "GBP": "Pound", "JPY": "Yen", "CHF": "Franc", "CAD": "Canadian $", "AUD": "Aussie $",
         "NZD": "Kiwi $", "XAU": "Gold", "XAG": "Silver", "CL": "Crude oil"}
_cache: Dict[str, List[Dict]] = {}


def load(path: str = GZ) -> Dict[str, List[Dict]]:
    if _cache and path == GZ:
        return _cache
    out: Dict[str, List[Dict]] = {}
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            row = {"date": r["date"]}
            for k, v in r.items():
                if k not in ("date", "market"):
                    row[k] = int(v) if v not in ("", None) else None
            out.setdefault(r["market"], []).append(row)
    for v in out.values():
        v.sort(key=lambda x: x["date"])
    if path == GZ:
        _cache.update(out)
    return out


def net(r: Dict, who: str) -> Optional[int]:
    a, b = r.get(f"{who}_long"), r.get(f"{who}_short")
    return a - b if a is not None and b is not None else None


def cot_index(rows: List[Dict], who: str = "nc", weeks: int = 156, at: int = -1) -> Optional[float]:
    """0–100: where the net position at ``at`` sits in the previous ``weeks`` reports."""
    i = len(rows) + at if at < 0 else at
    window = [net(r, who) for r in rows[max(0, i - weeks + 1): i + 1]]
    window = [x for x in window if x is not None]
    if len(window) < 26:
        return None
    lo, hi, now = min(window), max(window), window[-1]
    return round(100 * (now - lo) / (hi - lo), 1) if hi > lo else 50.0


def board(data: Optional[Dict[str, List[Dict]]] = None) -> List[Dict]:
    data = data or load()
    out = []
    for m, rows in data.items():
        if not rows:
            continue
        last, prev = rows[-1], rows[-2] if len(rows) > 1 else rows[-1]
        spec = cot_index(rows, "nc")
        out.append({"market": m, "name": NAMES.get(m, m), "date": last["date"], "oi": last.get("oi"),
                    "spec_net": net(last, "nc"), "spec_wow": (net(last, "nc") or 0) - (net(prev, "nc") or 0),
                    "spec_index": spec, "lev_index": cot_index(rows, "lev"), "comm_index": cot_index(rows, "comm"),
                    "flag": ("crowded long" if spec is not None and spec >= 90 else
                             "crowded short" if spec is not None and spec <= 10 else "")})
    return sorted(out, key=lambda x: x["market"])
