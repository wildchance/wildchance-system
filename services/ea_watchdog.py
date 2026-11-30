"""EA watchdog — tells the owner when MT5 stops talking (power cut, PC asleep, internet down).

Every 30 min while FX / gold trade (Sun 22:00 → Fri 21:00 UTC): the newest broker bar and the
newest account snapshot. Both silent for longer than OFFLINE_MIN → one alert; the first push
afterwards → a "back online" note with the downtime. While the EA is offline:
  • open trades keep their BROKER-side stop and TP3 (sent with the order) — the loss can't grow
  • TP1 / TP2 partials, breakeven and time exits pause until MT5 is back; EA v4.71 re-adopts
    its open trade on restart and carries on
"""

from __future__ import annotations

import datetime as dt
from typing import Dict, Optional

from decouple import config

KEY = "ea_watchdog"
OFFLINE_MIN = int(config("EA_OFFLINE_MIN", default="30"))


def market_open(now: dt.datetime) -> bool:
    wd, h = now.weekday(), now.hour
    if wd == 5:
        return False
    if wd == 4 and h >= 21:
        return False
    if wd == 6 and h < 22:
        return False
    return True


def assess(now: dt.datetime, last_bar: Optional[dt.datetime], last_acct: Optional[dt.datetime],
           state: Dict) -> Optional[str]:
    """Pure: returns the message to send (or None) and updates ``state`` {down, since}."""
    seen = max([t for t in (last_bar, last_acct) if t], default=None)
    age_min = (now - seen).total_seconds() / 60 if seen else None
    acct_age = (now - last_acct).total_seconds() / 60 if last_acct else None
    bar_age = (now - last_bar).total_seconds() / 60 if last_bar else None     # bar OPEN time: allow +30 min
    alive = (acct_age is not None and acct_age <= OFFLINE_MIN) or (bar_age is not None and bar_age <= OFFLINE_MIN + 30)
    offline = market_open(now) and not alive
    if offline and not state.get("down"):
        state.update(down=True, since=(seen or now).isoformat())
        ago = f"{age_min:.0f} min" if age_min is not None else "a long time"
        return (f"🔌 *EA OFFLINE* — no MT5 bars or account report for {ago} (last {seen:%a %H:%M} UTC)."
                if seen else "🔌 *EA OFFLINE* — the server has never heard from MT5.") + \
            ("\nOpen trades keep their broker stop + TP3 (sent with the order), so the loss can't grow — but "
             "TP1/TP2 partials and breakeven are paused until MT5 is back.\nCheck: power / internet / PC asleep "
             "/ MT5 closed / Algo Trading off. EA v4.71 re-adopts its open trade on restart.")
    if not offline and state.get("down") and seen and market_open(now):
        since = dt.datetime.fromisoformat(state["since"])
        mins = (seen - since).total_seconds() / 60
        state.update(down=False, since=None)
        return f"🔌 EA back online — MT5 reporting again after ≈{mins:.0f} min."
    return None


async def run(notify: bool = True) -> Dict:
    from services import data_store
    now = dt.datetime.now(dt.timezone.utc)
    last_bar = last_acct = None
    try:
        from sqlalchemy import func, select
        from database.db import AsyncSessionLocal
        from models.broker_bar_model import BrokerBar
        async with AsyncSessionLocal() as db:
            ts = (await db.execute(select(func.max(BrokerBar.ts)))).scalar()
        if ts:
            last_bar = ts if ts.tzinfo else ts.replace(tzinfo=dt.timezone.utc)
    except Exception:
        last_bar = None
    try:
        from routes.bridge import _accounts
        rec = [dt.datetime.fromisoformat(a["received_utc"]) for a in _accounts.values() if a.get("received_utc")]
        last_acct = max(rec) if rec else None
    except Exception:
        last_acct = None
    state, _ = await data_store.get(KEY)
    state = dict(state or {})
    msg = assess(now, last_bar, last_acct, state)
    await data_store.put(KEY, state)
    if msg and notify:
        try:
            from routes.bridge import REJECTED
            if REJECTED.get("n") and state.get("down"):
                msg += f"\n⚠️ {REJECTED['n']} EA pushes were refused (owner sync key missing/wrong) — that also looks 'offline'."
        except Exception:
            pass
        from services.owner_notify import send
        await send(msg)
    return {"down": state.get("down", False), "since": state.get("since"), "message": msg,
            "last_bar": last_bar and last_bar.isoformat(), "last_account": last_acct and last_acct.isoformat()}
