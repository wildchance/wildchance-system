"""The trading account — one place for its size, risk per trade and the portfolio guards.

  ACCOUNT_BALANCE   size used by every scan / lot card when no live EA snapshot exists
                    (default 25,000 — JustMarkets, Nov 2026)
  RISK_PCT          risk per trade, % of equity (0.5 % → $125 on 25k)
  HEAT_MAX_PCT      total open risk across all trades (2 % → 4 trades at 0.5 %)
  DD_BRAKE_PCT      equity this far below its peak → risk per trade × DD_BRAKE_MULT (0.5)

Compounding is automatic: the EA sizes every trade from CURRENT equity, so lots grow with
the account and shrink after losses. The brake halves risk in a drawdown and lifts once
equity recovers above the brake line. The app can only LOWER the EA's risk (the EA takes
min(its InpRiskPct, the gate's risk_pct)), never raise it.
"""

from __future__ import annotations

import datetime as dt
from typing import Dict, Optional

from decouple import config

BALANCE = float(config("ACCOUNT_BALANCE", default="25000"))
RISK_PCT = float(config("RISK_PCT", default="0.5"))
HEAT_MAX_PCT = float(config("HEAT_MAX_PCT", default="2.0"))
DD_BRAKE_PCT = float(config("DD_BRAKE_PCT", default="4.0"))
DD_BRAKE_MULT = float(config("DD_BRAKE_MULT", default="0.5"))
SNAP_MAX_AGE_MIN = 15
PEAK_KEY = "account_peak"


def risk_usd(balance: Optional[float] = None, pct: Optional[float] = None) -> float:
    return round((balance or BALANCE) * (RISK_PCT if pct is None else pct) / 100, 2)


def live_snapshot(now: Optional[dt.datetime] = None) -> Optional[Dict]:
    """Newest EA account snapshot (≤ 15 min old) — the real equity and open trades."""
    try:
        from routes.bridge import _accounts
    except Exception:
        return None
    now = now or dt.datetime.now(dt.timezone.utc)
    best = None
    for s in _accounts.values():
        try:
            t = dt.datetime.fromisoformat(s["received_utc"])
        except (KeyError, ValueError):
            continue
        if (now - t).total_seconds() <= SNAP_MAX_AGE_MIN * 60 and (best is None or t > best[0]):
            best = (t, s)
    return best[1] if best else None


def guard(equity: Optional[float], peak: Optional[float], open_positions: int,
          risk_pct: float = RISK_PCT) -> Dict:
    """Pure: risk multiplier from the drawdown, heat left, and a block reason when full."""
    dd = 100 * (peak - equity) / peak if equity and peak and peak > 0 else 0.0
    mult = DD_BRAKE_MULT if dd >= DD_BRAKE_PCT else 1.0
    per_trade = risk_pct * mult
    used = open_positions * risk_pct                       # open trades were sized at full risk at most
    left = max(0.0, HEAT_MAX_PCT - used)
    block = None
    if left < per_trade - 1e-9:
        block = f"HEAT {open_positions} open ≈ {used:.1f}% of {HEAT_MAX_PCT:.1f}% max"
    return {"dd_pct": round(dd, 2), "mult": mult, "risk_pct": round(min(per_trade, left), 3),
            "heat_used_pct": round(used, 2), "heat_left_pct": round(left, 2), "block": block,
            "brake": mult < 1}


async def note_peak(snapshot: Dict) -> float:
    """Track the equity high-water mark per login (persisted across restarts)."""
    from services import data_store
    key = str(snapshot.get("login") or "default")
    eq = float(snapshot.get("equity") or 0)
    peaks, _ = await data_store.get(PEAK_KEY)
    peaks = dict(peaks or {})
    if eq > float(peaks.get(key) or 0):
        peaks[key] = eq
        await data_store.put(PEAK_KEY, peaks)
    return float(peaks.get(key) or eq)


async def reset_peak() -> Dict:
    """After a withdrawal (or deposit): restart the high-water mark at the current equity."""
    from services import data_store
    snap = live_snapshot()
    if not snap:
        return {"ok": False, "reason": "no live EA account snapshot (is MT5 running?)"}
    key, eq = str(snap.get("login") or "default"), float(snap.get("equity") or 0)
    peaks, _ = await data_store.get(PEAK_KEY)
    peaks = dict(peaks or {})
    peaks[key] = eq
    await data_store.put(PEAK_KEY, peaks)
    return {"ok": True, "peak": eq}


async def status() -> Dict:
    snap = live_snapshot()
    if not snap:
        return {"live": False, "balance": BALANCE, "risk_pct": RISK_PCT, "risk_usd": risk_usd(),
                **guard(None, None, 0)}
    from services import data_store
    peaks, _ = await data_store.get(PEAK_KEY)
    eq = float(snap.get("equity") or 0)
    peak = max(float((peaks or {}).get(str(snap.get("login") or "default")) or 0), eq)
    g = guard(eq, peak, int(snap.get("all_positions") or snap.get("open_positions") or 0))   # manual trades count too
    return {"live": True, "balance": float(snap.get("balance") or 0), "equity": eq, "peak": round(peak, 2),
            "risk_usd": risk_usd(eq, g["risk_pct"]), **g}
