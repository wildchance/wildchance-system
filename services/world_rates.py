"""World interest rates — every central bank's policy rate, last move and next decision.

For foreign diversification: which economies pay the most carry over the dollar, who is hiking
or cutting, and how their markets (USD-priced country ETFs, free Yahoo data) are performing.
The table is the owner's paste of a world-rates page (data/world_rates.csv seeds it; POST
/terminal/rates/import replaces it with a fresh paste). Information only — not a trade signal.
"""
import csv
import datetime as dt
import os
import re
from typing import Dict, List, Optional

CSV = os.path.join(os.path.dirname(__file__), "..", "data", "world_rates.csv")
KEY = "world_rates_table"
FIELDS = ["asof", "country", "bank", "name", "rate", "prev", "change_bp", "last_meeting", "next_days"]

DM = {"United States", "Euro Area", "Japan", "United Kingdom", "Switzerland", "Canada", "Australia",
      "New Zealand", "Norway", "Sweden", "Denmark", "Singapore", "Hong Kong", "Israel"}
EM = {"Brazil", "Chile", "China", "Colombia", "Czech Republic", "Egypt", "Hungary", "India", "Indonesia",
      "South Korea", "Kuwait", "Malaysia", "Mexico", "Peru", "Philippines", "Poland", "Qatar", "Saudi Arabia",
      "South Africa", "Taiwan", "Thailand", "Turkey", "United Arab Emirates"}
# USD-priced country ETFs (free daily data) — how each market performs for a dollar investor
ETF = {"Brazil": "EWZ", "Mexico": "EWW", "India": "INDA", "Indonesia": "EIDO", "South Africa": "EZA",
       "Turkey": "TUR", "Poland": "EPOL", "Chile": "ECH", "South Korea": "EWY", "Taiwan": "EWT",
       "Thailand": "THD", "Malaysia": "EWM", "Saudi Arabia": "KSA", "China": "MCHI", "Philippines": "EPHE",
       "Peru": "EPU", "Colombia": "GXG", "United Arab Emirates": "UAE", "Qatar": "QAT", "Japan": "EWJ",
       "United Kingdom": "EWU", "Euro Area": "EZU", "Canada": "EWC", "Australia": "EWA", "Switzerland": "EWL",
       "United States": "SPY"}

_LINE = re.compile(r"^(\S+)\t(.+?)\t([\d.]+)%\t([\d.]+)%\t(-?\d+)bp\t([A-Z][a-z]{2} \d{2}, \d{4})\t(.+)$")


def tier(country: str) -> str:
    return "DM" if country in DM else "EM" if country in EM else "Frontier"


def parse(text: str, asof: str) -> List[Dict]:
    """The pasted table: a country line, then 'CODE<tab>Bank<tab>3.75%<tab>3.75%<tab>0bp<tab>Nov 04, 2026<tab>1 day'.
    Euro-member rows repeat the ECB — they collapse into one 'Euro Area' row."""
    rows, country, seen_ecb = [], None, False
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        m = _LINE.match(line.strip("﻿"))
        if not m:
            country = line.strip()
            continue
        code, name, rate, prev, bp, last, nxt = m.groups()
        if code == "ECB":
            if seen_ecb:
                continue
            seen_ecb, country = True, "Euro Area"
        days = re.match(r"(\d+) day", nxt.strip())
        rows.append({"asof": asof, "country": country or "?", "bank": code, "name": name.strip(),
                     "rate": float(rate), "prev": float(prev), "change_bp": int(bp),
                     "last_meeting": dt.datetime.strptime(last, "%b %d, %Y").date().isoformat(),
                     "next_days": int(days.group(1)) if days else None})
    return rows


def load_csv(path: str = CSV) -> List[Dict]:
    out = []
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out.append({**r, "rate": float(r["rate"]), "prev": float(r["prev"]), "change_bp": int(r["change_bp"]),
                        "next_days": int(r["next_days"]) if r["next_days"] not in ("", None) else None})
    return out


def write_csv(rows: List[Dict], path: str = CSV) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k) for k in FIELDS})


def stance(r: Dict, today: dt.date) -> str:
    """hiking / cutting / hold — the last move, if it was within a year."""
    try:
        recent = (today - dt.date.fromisoformat(r["last_meeting"])).days <= 365
    except (TypeError, ValueError):
        recent = False
    if not recent or r["change_bp"] == 0:
        return "hold"
    return "hiking" if r["change_bp"] > 0 else "cutting"


def view(rows: List[Dict], today: Optional[dt.date] = None, perf: Optional[Dict[str, Dict]] = None) -> Dict:
    """Rows enriched with tier, carry over the Fed, stance, next decision date; plus EM highlights."""
    today = today or dt.date.today()
    asof = dt.date.fromisoformat(rows[0]["asof"]) if rows and rows[0].get("asof") else today
    usd = next((r["rate"] for r in rows if r["country"] == "United States"), None)
    out = []
    for r in rows:
        nxt = (asof + dt.timedelta(days=r["next_days"])).isoformat() if r.get("next_days") is not None else None
        p = (perf or {}).get(r["country"]) or {}
        out.append({**r, "tier": tier(r["country"]), "stance": stance(r, today), "next_date": nxt,
                    "carry_vs_usd": round(r["rate"] - usd, 2) if usd is not None else None,
                    "etf": ETF.get(r["country"]), "perf": p or None})
    em = [x for x in out if x["tier"] == "EM"]
    hikers = sorted([x for x in out if x["stance"] == "hiking"], key=lambda x: -x["change_bp"])
    cutters = sorted([x for x in out if x["stance"] == "cutting"], key=lambda x: x["change_bp"])
    upcoming = sorted([x for x in out if x["next_date"] and x["next_date"] >= today.isoformat()],
                      key=lambda x: x["next_date"])
    # EM that pay carry AND whose market is up over 3 months for a dollar investor
    strong = sorted([x for x in em if (x["carry_vs_usd"] or 0) > 0 and (x.get("perf") or {}).get("m3", 0) > 0],
                    key=lambda x: -((x["perf"] or {}).get("m3") or 0))
    return {"asof": asof.isoformat(), "usd_rate": usd, "rows": out,
            "em_carry": sorted(em, key=lambda x: -(x["carry_vs_usd"] or -99))[:10],
            "em_strong": strong[:8], "hikers": hikers[:10], "cutters": cutters[:10], "upcoming": upcoming[:15],
            "counts": {"banks": len(out), "hiking": len(hikers), "cutting": len(cutters)}}


def returns(closes: List[float]) -> Dict:
    """1M / 3M / 12M % from daily closes (≈21 / 63 / 252 sessions)."""
    def r(n):
        return round(100 * (closes[-1] / closes[-1 - n] - 1), 1) if len(closes) > n and closes[-1 - n] else None
    return {"m1": r(21), "m3": r(63), "y1": r(252), "last": closes[-1] if closes else None}


async def performance() -> Dict[str, Dict]:
    """Country ETF returns from free daily data (Yahoo via the pool); missing → left out."""
    import asyncio
    from services.price_pool import alt_values

    async def one(country, tick):
        try:
            d = await asyncio.wait_for(alt_values(tick, "1day", 260), timeout=8)
        except Exception:
            d = None
        vals = sorted((d or {}).get("values") or [], key=lambda v: str(v["datetime"]))
        closes = [float(v["close"]) for v in vals if v.get("close") not in (None, "")]
        return country, (returns(closes) if len(closes) > 22 else None)
    res = await asyncio.gather(*[one(c, t) for c, t in ETF.items()])
    return {c: p for c, p in res if p}


async def table() -> List[Dict]:
    """The owner's latest import (stored), else the seeded CSV."""
    try:
        from services import data_store
        v, _ = await data_store.get(KEY)
        if v and v.get("rows"):
            return v["rows"]
    except Exception:
        pass
    return load_csv()


async def import_text(text: str, asof: Optional[str] = None) -> Dict:
    rows = parse(text, asof or dt.date.today().isoformat())
    if len(rows) < 10:
        return {"ok": False, "reason": f"only {len(rows)} rows parsed — paste the whole table"}
    from services import data_store
    await data_store.put(KEY, {"rows": rows})
    return {"ok": True, "rows": len(rows)}
