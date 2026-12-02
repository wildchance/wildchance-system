"""Signal tracker — every card we send is followed to TP / SL on live prices, no MT5 needed.

record()  any engine (sniper, Z-setups, auto CBDR, swing, Asia→London) and the owner's
          manual signals (/signals/track) add entry / stop / targets. pending=True waits
          for price to reach the entry (limit / stop orders).
check()   every 5 min: walks 5-min bars since the signal (15-min once older than a day):
            fill (pending) → stop before TP1 = LOSS · TP1 = WIN, post a flash card at once,
            stop moves to entry · TP2 / TP3 = another card · back to entry after TP1 = the
            rest is breakeven (still a WIN) · last target = closed
          A signal still open after TRACK_EXPIRE_H (72) closes at the last price: within
          ±BE pips = BREAKEVEN, else win / loss. Same-bar stop + target counts the stop.
stats()   wins / losses / breakevens / win rate / pips — the signal journal.
Stored as JSON in Neon (data_store 'signal_log', newest 500).
"""

from __future__ import annotations

import datetime as dt
import time
import uuid
from typing import Dict, List, Optional

from decouple import config

EXPIRE_H = float(config("TRACK_EXPIRE_H", default="72"))
BE_PIPS = float(config("JOURNAL_BE_PIPS", default="1.0"))
KEY = "signal_log"
KEEP = 500


def _pips(symbol: str, side: str, a: float, b: float) -> float:
    from services.flash_card import pips
    return pips(symbol, side, a, b)


async def _load() -> List[Dict]:
    from services import data_store
    v, _ = await data_store.get(KEY)
    return list(v or [])


async def _save(rows: List[Dict]) -> None:
    from services import data_store
    await data_store.put(KEY, rows[-KEEP:])


# How long a signal may stay open before it is marked to market. Sniper records written before
# v196 carry no window → the 14-day swing window, so a week-long swing (EUR/NZD) is not cut at 72 h.
HOLD_H = {"sniper": 14 * 24.0, "z-setup": 48.0, "asia-london": 24.0}


def hold_hours(s: Dict) -> float:
    return float(s.get("hold_h") or HOLD_H.get(str(s.get("source", "")).split("+")[0], EXPIRE_H))


def new_signal(symbol: str, side: str, entry: float, stop: float, targets: List[float], source: str,
               pending: bool = False, ts: Optional[float] = None, votes: Optional[Dict] = None,
               hold_h: Optional[float] = None) -> Dict:
    side = "BUY" if str(side).upper() in ("BUY", "LONG") else "SELL"
    tps = [float(t) for t in targets if t is not None]
    sgn = 1 if side == "BUY" else -1
    tps = sorted({t for t in tps if (t - entry) * sgn > 0}, key=lambda t: abs(t - entry))
    return {"id": uuid.uuid4().hex[:10], "symbol": symbol.upper(), "side": side, "entry": float(entry),
            "stop": float(stop), "targets": tps, "source": source, "pending": bool(pending),
            "filled": not pending, "sent_at": ts if ts is not None else time.time(), "hits": [], "result": "open",
            "stop_now": float(stop), "closed_at": None, "pips": None, "votes": dict(votes or {}),
            "hold_h": float(hold_h or HOLD_H.get(source, EXPIRE_H))}


def realised_pips(s: Dict, close: Optional[float]) -> float:
    """Equal slice per target: a hit slice pays its target's pips, the rest pays the close
    (breakeven after TP1 = 0). NZD/USD TP1 then BE = TP1 pips ÷ 3, not 0."""
    tps = s.get("targets") or []
    n = max(1, len(tps))
    hit = {h["tp"] for h in s.get("hits") or []}
    banked = sum(_pips(s["symbol"], s["side"], s["entry"], t) for i, t in enumerate(tps) if i + 1 in hit)
    rest = (n - len(hit)) * (_pips(s["symbol"], s["side"], s["entry"], close) if close is not None else 0.0)
    return round((banked + rest) / n, 1)


def banked_pips(s: Dict) -> float:
    """What the hit targets of a still-open signal have banked so far."""
    tps = s.get("targets") or []
    hit = {h["tp"] for h in s.get("hits") or []}
    n = max(1, len(tps))
    return round(sum(_pips(s["symbol"], s["side"], s["entry"], t) for i, t in enumerate(tps) if i + 1 in hit) / n, 1)


def same_trade(r: Dict, s: Dict, tol: float = 0.0015) -> bool:
    """An OPEN record for the same market + side whose stop is the same level (± 0.15 %) is the same
    trade — a next-day re-send with a nudged entry (NZD/USD 0.54552 → 0.54511, stop 0.54784) included."""
    return (r.get("result") == "open" and r["symbol"] == s["symbol"] and r["side"] == s["side"]
            and abs(r["stop"] - s["stop"]) <= tol * abs(s["stop"]))


async def has_open(symbol: str, side: str) -> bool:
    """Is a trade on this market + side still open in the tracker (any day)?"""
    sym, sd = symbol.upper(), ("BUY" if str(side).upper() in ("BUY", "LONG") else "SELL")
    return any(r["result"] == "open" and r["symbol"] == sym and r["side"] == sd for r in await _load())


def cut_by_time(r: Dict) -> bool:
    """Closed by the OLD 72 h mark-to-market (not by its stop or its last target): no target hit
    and the recorded pips are not the stop distance."""
    if r.get("result") not in ("win", "loss", "breakeven") or r.get("hits") or r.get("pips") is None:
        return False
    stop_pips = _pips(r["symbol"], r["side"], r["entry"], r["stop"])
    return abs(r["pips"] - round(stop_pips, 1)) > 0.5


def rescore(rows: List[Dict], now: Optional[float] = None, days: float = 14) -> int:
    """Re-open sniper signals of the last ``days`` that the old rule closed at 72 h, so they are
    replayed from send time under the new rules (swing hold, real fills). Once per record."""
    now = now or time.time()
    n = 0
    for r in rows:
        if r.get("rescored") or r.get("manual") or str(r.get("source", "")).split("+")[0] != "sniper":
            continue
        if now - r.get("sent_at", 0) > days * 86400 or not cut_by_time(r):
            continue
        r.update(rescored=True, old_result=r["result"], old_pips=r["pips"], result="open", pips=None,
                 closed_at=None, hits=[], stop_now=r["stop"], last_ts=r["sent_at"] - 300)
        r.setdefault("hold_h", 14 * 24)
        n += 1
    return n


def parse_add(args: List[str]) -> Dict:
    """/signal add EUR/NZD BUY 2.00149 1.99619 2.00680,2.01211,2.01576 2026-11-29T18:01 [sniper]
    → kwargs for record(); time is UTC; raises ValueError with a usage hint."""
    usage = ("usage: /signal add SYMBOL BUY|SELL ENTRY STOP TP1,TP2,TP3 YYYY-MM-DDTHH:MM(UTC) [engine]")
    if len(args) < 6:
        raise ValueError(usage)
    sym, side = args[0].upper(), args[1].upper()
    if side not in ("BUY", "SELL"):
        raise ValueError(usage)
    entry, stop = float(args[2]), float(args[3])
    tps = [float(x) for x in args[4].split(",") if x]
    t = dt.datetime.fromisoformat(args[5])
    t = t.replace(tzinfo=dt.timezone.utc) if t.tzinfo is None else t
    if (stop - entry) * (1 if side == "BUY" else -1) >= 0 or not tps:
        raise ValueError("the stop must be on the losing side of the entry, with at least one target")
    return {"symbol": sym if "/" in sym or len(sym) != 6 else f"{sym[:3]}/{sym[3:]}", "side": side, "entry": entry,
            "stop": stop, "targets": tps, "source": (args[6] if len(args) > 6 else "manual"), "ts": t.timestamp(),
            "hold_h": 14 * 24}


FILL_TOL_R = float(config("TRACK_FILL_TOL_R", default="0.1"))


def near_miss(s: Dict) -> Optional[str]:
    """'TP2 missed by 3.1 pips (best 0.54122)' — the next target the trade got closest to."""
    if s.get("mfe") is None or not s.get("targets"):
        return None
    k = len(s.get("hits") or [])
    if k >= len(s["targets"]):
        return None
    t = s["targets"][k]
    gap = abs(_pips(s["symbol"], s["side"], s["mfe"], t))
    return f"TP{k + 1} missed by {gap:.1f} pips (best {s['mfe']:g})"


def force_fill(r: Dict) -> Dict:
    """Owner override: this signal counts as filled at its entry (the card was valid where it was
    sent); replay from send time — TP cards already posted are not re-posted."""
    r.update(pending=False, filled=True, fillcheck=False, fillchecked=True, forced_fill=True, hits=[],
             stop_now=r["stop"], last_ts=r["sent_at"] - 300, result="open", pips=None, closed_at=None, rescored=True)
    r.setdefault("carded", [])
    return r


# Owner override, 1 Dec 2026: NZD/USD counts as filled at 0.54552 (TP1 hit, TP2 nearly).
FORCE = [{"key": "nzdusd-2026-11-30", "symbol": "NZD/USD", "side": "SELL", "entry": 0.54552, "stop": 0.54784}]


def force_known(rows: List[Dict]) -> int:
    n = 0
    for f in FORCE:
        if any(r.get("force_key") == f["key"] for r in rows):
            continue
        cand = [r for r in rows if r["symbol"] == f["symbol"] and r["side"] == f["side"]
                and abs(r["entry"] - f["entry"]) <= 1e-5 and abs(r["stop"] - f["stop"]) <= 1e-5
                and r.get("result") in ("open", "unfilled") and not r.get("manual")]
        if cand:
            r = min(cand, key=lambda x: x["sent_at"])
            force_fill(r)["force_key"] = f["key"]
            n += 1
    return n


def find(rows: List[Dict], ref: str, states=("open",)) -> Optional[Dict]:
    """A record by short id (first 6+ chars) or by market (latest in ``states``)."""
    ref = ref.strip()
    by_id = [r for r in rows if len(ref) >= 6 and str(r.get("id", "")).startswith(ref.lower())]
    if by_id:
        return by_id[0]
    want = ref.upper().replace("/", "")
    cand = [r for r in rows if r["symbol"].replace("/", "") == want and r.get("result") in states]
    return max(cand, key=lambda x: x["sent_at"]) if cand else None


def mark_tp(r: Dict, n: int, now: Optional[float] = None) -> Dict:
    """Owner audit: targets 1..n were hit. Filled, stop at breakeven, no flash card, never reset."""
    now = now or time.time()
    n = max(0, min(n, len(r.get("targets") or [])))
    r.update(filled=True, pending=False, manual=True, fillcheck=False, fillchecked=True, rescored=True)
    r["hits"] = [{"tp": i + 1, "price": r["targets"][i], "ts": now} for i in range(n)]
    r.setdefault("carded", [])
    r["carded"] = sorted(set(r["carded"]) | set(range(1, n + 1)))
    if n:
        r["stop_now"] = r["entry"]
    if n and n >= len(r["targets"]):
        r.update(result="win", pips=realised_pips(r, r["targets"][-1]), closed_at=now)
    return r


def mark_close(r: Dict, how: str, pips: Optional[float] = None, now: Optional[float] = None) -> Dict:
    """Owner audit: close as win / loss / be (pips optional: stop distance for a loss, banked for BE)."""
    now = now or time.time()
    how = how.lower()
    r.update(manual=True, filled=True, pending=False, closed_at=now)
    if how in ("loss", "l", "sl"):
        r.update(result="loss", hits=r.get("hits") or [],
                 pips=pips if pips is not None else round(_pips(r["symbol"], r["side"], r["entry"], r["stop"]), 1))
    elif how in ("be", "breakeven"):
        r.update(result="win" if r.get("hits") else "breakeven",
                 pips=pips if pips is not None else realised_pips(r, r["entry"]))
    else:
        r.update(result="win", pips=pips if pips is not None else realised_pips(r, r["entry"]))
    return r


# Owner's audited ledger, 1 Dec 2026 (every setup sent since last week, checked on the charts).
LEDGER = [{"key": "ledger-eurnzd-tp1", "symbol": "EUR/NZD", "side": "BUY", "entry": 2.00149, "tp": 1},
          {"key": "ledger-nzdusd-tp1", "symbol": "NZD/USD", "side": "SELL", "entry": 0.54552, "tp": 1}]


LEDGER_BEFORE = dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc).timestamp()   # only the audited trades


def apply_ledger(rows: List[Dict]) -> int:
    """Audited TP hits recorded once — they hold even while price data for the market is missing."""
    n = 0
    for e in LEDGER:
        if any(e["key"] in (r.get("ledger") or []) for r in rows):
            continue
        cand = [r for r in rows if r["symbol"] == e["symbol"] and r["side"] == e["side"]
                and abs(r["entry"] - e["entry"]) <= 1e-5 and r.get("result") in ("open", "unfilled")
                and r["sent_at"] < LEDGER_BEFORE]
        if not cand:
            continue
        r = max(cand, key=lambda x: x["sent_at"])
        if len(r.get("hits") or []) < e["tp"]:
            mark_tp(r, e["tp"])
        r["result"] = "open" if len(r["hits"]) < len(r["targets"]) else r["result"]
        r.setdefault("ledger", []).append(e["key"])
        n += 1
    return n


# The owner's audited book (every sniper card since Mon 23 Nov 2026, checked on the charts, 1 Dec).
# It is the source of truth: each trade is SET to this state whatever the replays did, and any other
# sniper record in the window that counts (open / win / loss / BE) is voided — it is not in the audit.
AUDIT_KEY = "owner-audit-2026-12-01"
AUDIT_FROM = dt.datetime(2026, 11, 23, tzinfo=dt.timezone.utc).timestamp()
AUDIT_TO = dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc).timestamp()   # cards sent today are tracked normally
AUDIT = [
    {"symbol": "EUR/USD", "side": "SELL", "entry": 1.09637, "stop": 1.09882,
     "targets": [1.09393, 1.09148, 1.08545], "ts": "2026-11-24T04:03:00+00:00", "tp": 2, "state": "win"},
    {"symbol": "NZD/USD", "side": "SELL", "entry": 0.54720, "stop": 0.54970,
     "targets": [0.54469, 0.54219, 0.54165], "ts": "2026-11-27T16:01:00+00:00", "tp": 0, "state": "loss"},
    {"symbol": "EUR/NZD", "side": "BUY", "entry": 2.00149, "stop": 1.99619,
     "targets": [2.00680, 2.01211, 2.01576], "ts": "2026-11-29T18:01:00+00:00", "tp": 1, "state": "open"},
    {"symbol": "NZD/USD", "side": "SELL", "entry": 0.54552, "stop": 0.54784,
     "targets": [0.54321, 0.54090, 0.54000], "ts": "2026-11-30T06:00:00+00:00", "tp": 1, "state": "open"},
    {"symbol": "EUR/CHF", "side": "SELL", "entry": 0.91413, "stop": 0.91815,
     "targets": [0.91011, 0.90609, 0.90214], "ts": "2026-11-26T01:04:00+00:00", "tp": 0, "state": "open"},
]

# EUR/CHF card details arrived after the audit first ran (owner, 1 Dec): add it if it is missing.
CHF_KEY = "owner-audit-2026-12-01-eurchf"


def audit_eurchf(rows: List[Dict], now: Optional[float] = None) -> int:
    if any(r.get("audit") == CHF_KEY for r in rows):
        return 0
    now = now or time.time()
    a = AUDIT[-1]
    r = _audit_match(rows, a, set())
    if r is None or r.get("result") not in ("open",) or not r.get("manual"):
        if r is None:
            r = new_signal(a["symbol"], a["side"], a["entry"], a["stop"], a["targets"], "sniper", False,
                           ts=dt.datetime.fromisoformat(a["ts"]).timestamp(), hold_h=14 * 24)
            r["added_late"] = True
            rows.append(r)
        r.update(filled=True, pending=False, fillcheck=False, fillchecked=True, rescored=True, manual=True,
                 last_ts=now, pips=None, closed_at=None, result="open", hits=[], stop_now=r["stop"])
    r["audit"] = CHF_KEY
    return 1


def _audit_match(rows: List[Dict], a: Dict, taken: set) -> Optional[Dict]:
    cand = [r for r in rows if id(r) not in taken and r["symbol"] == a["symbol"]
            and r.get("result") not in ("duplicate",)
            and (a["entry"] is None or abs(r["entry"] - a["entry"]) <= 2e-5)
            and (a["side"] is None or r["side"] == a["side"])
            and AUDIT_FROM <= r["sent_at"] < AUDIT_TO]
    live = [r for r in cand if r.get("result") != "void"] or cand
    return max(live, key=lambda x: x["sent_at"]) if live else None


def reconcile(rows: List[Dict], now: Optional[float] = None) -> int:
    """Apply the owner's audited book once (AUDIT_KEY). Open trades keep being tracked from now on —
    the next target still gets its card; old history is never replayed over the audit again."""
    if any(r.get("audit") == AUDIT_KEY for r in rows):
        return 0
    now = now or time.time()
    taken: set = set()
    n = 0
    for a in AUDIT:
        r = _audit_match(rows, a, taken)
        if r is None:
            if a["entry"] is None:
                continue                                   # nothing to seed from (no card details)
            ts = dt.datetime.fromisoformat(a["ts"]).timestamp()
            r = new_signal(a["symbol"], a["side"], a["entry"], a["stop"], a["targets"], "sniper", False,
                           ts=ts, hold_h=14 * 24)
            r["added_late"] = True
            rows.append(r)
        taken.add(id(r))
        k = a["tp"]
        r.update(filled=True, pending=False, fillcheck=False, fillchecked=True, rescored=True, manual=True,
                 audit=AUDIT_KEY, last_ts=now, pips=None, closed_at=None, result="open")
        r["hits"] = [{"tp": i + 1, "price": r["targets"][i], "ts": now} for i in range(min(k, len(r["targets"])))]
        r["carded"] = sorted(set(r.get("carded") or []) | set(range(1, k + 1)))
        r["stop_now"] = r["entry"] if k else r["stop"]
        if a["state"] == "loss":
            r.update(result="loss", closed_at=now, pips=round(_pips(r["symbol"], r["side"], r["entry"], r["stop"]), 1))
        elif a["state"] == "win":
            r.update(result="win", closed_at=now, pips=realised_pips(r, r["entry"]))
        n += 1
    for r in rows:                                         # anything else in the window is not a trade
        if (id(r) not in taken and AUDIT_FROM <= r.get("sent_at", 0) < AUDIT_TO
                and str(r.get("source", "")).split("+")[0] == "sniper"
                and r.get("result") in ("open", "win", "loss", "breakeven")):
            r.update(result="void", manual=True, audit=AUDIT_KEY, closed_at=now, void_reason="not in the owner audit")
            n += 1
    if n == 0:
        rows.append({"id": "audit-marker", "symbol": "-", "side": "-", "entry": 0, "stop": 0, "targets": [],
                     "source": "audit", "result": "void", "sent_at": now, "hits": [], "audit": AUDIT_KEY})
    return n


def spot_step(s: Dict, price: float, now: Optional[float] = None) -> List[Dict]:
    """Real-time check from the live price (EA / free pool) between bar fetches: a price beyond the
    next target means that target traded; beyond the stop means it closed. The bar replay keeps its
    place (last_ts is restored) so intrabar highs and lows are still read when the bars arrive."""
    if s.get("result") != "open" or s.get("fillcheck") or not s.get("filled") or not price:
        return []
    now = now or time.time()
    keep = s.get("last_ts", s["sent_at"] - 300)
    ev = step(s, [{"ts": now, "open": price, "high": price, "low": price, "close": price}], now=now, retest=False)
    if s["result"] == "open":
        s["last_ts"] = keep
    return ev


def refill(rows: List[Dict]) -> int:
    """Open records written before real-fill tracking assumed a fill at send time (NZD/USD sell
    limit 0.54552, never filled on the account). Replay each once with the fill rule."""
    n = 0
    for r in rows:
        if r.get("result") != "open" or r.get("fillchecked") or r.get("pending") or "hold_h" in r or r.get("manual"):
            continue                                   # newer records decided the fill when they were recorded
        r.update(fillchecked=True, fillcheck=True, hits=[], stop_now=r["stop"], last_ts=r["sent_at"] - 300,
                 rescored=True)
        r.setdefault("carded", [])                     # TP cards already posted are never re-posted
        n += 1
    return n


# Sniper cards that went out but were never recorded (owner's proof, 1 Dec 2026). Added once.
SEED = [{"seed": "eurnzd-2026-11-29", "symbol": "EUR/NZD", "side": "BUY", "entry": 2.00149, "stop": 1.99619,
         "targets": [2.00680, 2.01211, 2.01576], "source": "sniper", "ts": "2026-11-29T18:01:00+00:00"}]


def seed_missing(rows: List[Dict]) -> int:
    n = 0
    for sd in SEED:
        if any(r.get("seed") == sd["seed"] for r in rows):
            continue
        ts = dt.datetime.fromisoformat(sd["ts"]).timestamp()
        s = new_signal(sd["symbol"], sd["side"], sd["entry"], sd["stop"], sd["targets"], sd["source"], False,
                       ts=ts, hold_h=14 * 24)
        s.update(seed=sd["seed"], fillcheck=True, rescored=True, added_late=True, carded=[1, 2, 3])
        rows.append(s)
        n += 1
    return n


def repip(rows: List[Dict]) -> int:
    """Closed wins whose TP1 slice was never counted (closed at breakeven, booked 0 pips) get their
    realised pips. Once per record."""
    n = 0
    for r in rows:
        if r.get("repipped") or r.get("result") != "win" or not r.get("hits") or r.get("pips") not in (0, 0.0):
            continue
        if len(r["hits"]) >= len(r.get("targets") or []):
            continue                                   # all targets hit: already full pips
        r["pips"] = realised_pips(r, r["entry"])
        r["repipped"] = True
        n += 1
    return n


def dedupe(rows: List[Dict]) -> int:
    """Mark later copies of the same open trade as 'duplicate' (kept for the record, never stepped
    or counted). Returns how many were marked."""
    n = 0
    opens = sorted([r for r in rows if r.get("result") == "open"], key=lambda r: r["sent_at"])
    for i, r in enumerate(opens):
        if r.get("result") != "open":
            continue
        for later in opens[i + 1:]:
            if later.get("result") == "open" and same_trade(r, later):
                later["result"] = "duplicate"
                later["closed_at"] = time.time()
                if later.get("source") and later["source"] not in r["source"].split("+"):
                    r["source"] = f"{r['source']}+{later['source']}"
                n += 1
    return n


def is_limit(side: str, entry: float, stop: float, price: Optional[float], frac: float = 0.1) -> bool:
    """Entry BETTER than the live price by more than ``frac`` × risk = a limit order still waiting
    (a sell above price / a buy below price) — not a fill."""
    if not price:
        return False
    risk = abs(entry - stop)
    sgn = 1 if str(side).upper() in ("BUY", "LONG") else -1
    return risk > 0 and sgn * (price - entry) > frac * risk


async def _last_price(symbol: str) -> Optional[float]:
    """Live price from free sources only (EA M15 bars, then the free pool) — never TwelveData."""
    sym = symbol if "/" in symbol or len(symbol) != 6 else f"{symbol[:3]}/{symbol[3:]}"
    try:
        from services import broker_feed
        d = await broker_feed.td_values(sym, "15min", 2)
        if d and d.get("values"):
            return float(max(d["values"], key=lambda v: str(v["datetime"]))["close"])
    except Exception:
        pass
    try:
        from services.price_pool import alt_values
        d = await alt_values(sym, "15min", 2)
        if d and d.get("values"):
            return float(max(d["values"], key=lambda v: str(v["datetime"]))["close"])
    except Exception:
        pass
    return None


async def tag(sig_id: str, key: str, value) -> bool:
    """Attach information to a tracked signal (e.g. the currency-trend flag) — never changes its outcome."""
    try:
        rows = await _load()
        for r in rows:
            if r.get("id") == sig_id:
                r[key] = value
                await _save(rows)
                return True
    except Exception:
        pass
    return False


async def record(symbol: str, side: str, entry: float, stop: float, targets: List[float], source: str,
                 pending: Optional[bool] = None, votes: Optional[Dict] = None, hold_h: Optional[float] = None,
                 price: Optional[float] = None, ts: Optional[float] = None) -> Optional[Dict]:
    try:
        if ts is not None:                     # a missed card added later: replay from its send time
            s = new_signal(symbol, side, entry, stop, targets, source, False, ts=ts, votes=votes, hold_h=hold_h)
            s.update(fillcheck=True, rescored=True, added_late=True)
            rows = await _load()
            if any(same_trade(r, s) or (r["symbol"] == s["symbol"] and r["side"] == s["side"]
                                         and abs(r["entry"] - s["entry"]) <= 0.0005 * s["entry"]
                                         and abs(r["sent_at"] - s["sent_at"]) < 86400) for r in rows):
                return None                    # already tracked
            rows.append(s)
            await _save(rows)
            return s
        if pending is None:                    # limit entries away from price wait for a real fill
            pending = is_limit(side, entry, stop, price if price is not None else await _last_price(symbol))
        s = new_signal(symbol, side, entry, stop, targets, source, pending, votes=votes, hold_h=hold_h)
        if not s["targets"] or (s["stop"] - s["entry"]) * (1 if s["side"] == "BUY" else -1) >= 0:
            return None
        rows = await _load()
        day = time.strftime("%Y-%m-%d", time.gmtime(s["sent_at"]))
        for r in rows:                         # another engine already tracks this trade → one record
            if r["result"] == "open" and r["symbol"] == s["symbol"] and r["side"] == s["side"] \
                    and abs(r["entry"] - s["entry"]) <= 0.0005 * s["entry"] and s["sent_at"] - r["sent_at"] < 6 * 3600:
                if s["source"] not in r["source"].split("+"):
                    r["source"] = f"{r['source']}+{s['source']}"
                    await _save(rows)
                return r
        for r in rows:                         # same open trade re-sent later (same market, side and stop) → one record
            if same_trade(r, s):
                return r
        for r in rows:                         # same signal re-sent the same day → keep one
            if (r["symbol"], r["side"], r["source"], round(r["entry"], 3)) == \
                    (s["symbol"], s["side"], s["source"], round(s["entry"], 3)) and \
                    time.strftime("%Y-%m-%d", time.gmtime(r["sent_at"])) == day:
                return r
        try:                                              # risk-reward audit, frozen at send time
            from services import rr_audit
            s["audit"] = await rr_audit.audit_live(s["symbol"], s["side"], s["entry"], s["stop"], s["targets"])
        except Exception:
            pass
        rows.append(s)
        await _save(rows)
        from services import snapshots
        await snapshots.capture(s)                        # freeze what we knew at send time
        return s
    except Exception as e:
        from services import errors
        errors.swallow("signal_tracker.record", e)
        return None


def step(s: Dict, bars: List[Dict], now: Optional[float] = None, retest: bool = True) -> List[Dict]:
    """Advance one signal through bars (oldest-first, 'ts' unix). Returns events."""
    events: List[Dict] = []
    sgn = 1 if s["side"] == "BUY" else -1
    for b in bars:
        if b["ts"] < s.get("last_ts", s["sent_at"] - 300) or s["result"] != "open":
            continue
        if s.pop("fillcheck", False):                  # price when the card went out → limit or market fill?
            s["pending"] = is_limit(s["side"], s["entry"], s["stop"], b["open"])
            s["filled"] = not s["pending"]
        s["last_ts"] = b["ts"] + 1
        hi, lo = b["high"], b["low"]
        if not s["filled"]:
            tol = FILL_TOL_R * abs(s["entry"] - s["stop"])        # within 0.1R of the entry (spread) = filled
            if (sgn < 0 and hi >= s["entry"] - tol) or (sgn > 0 and lo <= s["entry"] + tol):
                s["filled"] = True
                events.append({"kind": "filled"})
            else:
                continue
        adverse = lo if sgn > 0 else hi
        favour = hi if sgn > 0 else lo
        if s.get("mfe") is None or (favour - s["mfe"]) * sgn > 0:
            s["mfe"] = favour                                       # best price reached (near-miss study)
        if (adverse - s["stop_now"]) * sgn <= 0:                       # stop (or breakeven) reached
            if s["hits"]:
                s["result"], close = "win", s["stop_now"]              # TP1 banked, rest at entry
            else:
                s["result"], close = "loss", s["stop"]
            s["pips"] = realised_pips(s, close)
            s["closed_at"] = b["ts"]
            events.append({"kind": "closed", "result": s["result"]})
            break
        for i, t in enumerate(s["targets"]):
            if i < len(s["hits"]):
                continue
            if (favour - t) * sgn >= 0:
                s["hits"].append({"tp": i + 1, "price": t, "ts": b["ts"]})
                s["stop_now"] = s["entry"]                              # move to breakeven
                events.append({"kind": "tp", "tp": i + 1, "price": t})
            else:
                break
        if retest:                                   # real bars only — a one-price spot "bar" is too noisy
            retest_held(s, b, adverse, events)
        if len(s["hits"]) == len(s["targets"]):
            s["result"] = "win"
            s["pips"] = round(_pips(s["symbol"], s["side"], s["entry"], s["targets"][-1]), 1)
            s["closed_at"] = b["ts"]
            events.append({"kind": "closed", "result": "win"})
            break
    now = now or time.time()
    if s["result"] == "open" and now - s["sent_at"] > hold_hours(s) * 3600:
        last = bars[-1]["close"] if bars else s["entry"]
        p = _pips(s["symbol"], s["side"], s["entry"], last) if s["filled"] else 0.0
        if not s["filled"]:
            s["result"] = "unfilled"                                    # the limit never traded: not a trade
        else:
            s["result"] = "win" if s["hits"] else ("breakeven" if abs(p) <= BE_PIPS
                                                    else "win" if p > 0 else "loss")
        s["pips"], s["closed_at"] = round(p, 1), now
        events.append({"kind": "expired", "result": s["result"]})
    return events


RETEST_ZONE_R = 0.25


def retest_held(s: Dict, b: Dict, adverse: float, events: List[Dict]) -> None:
    """After TP1 (stop at breakeven): price pulls back to within 0.25R of the entry without touching it, then a
    bar CLOSES back beyond the high (buy) / low (sell) of the bar that made that pullback's extreme → the retest
    held, the runner is alive. Information for the trade already held — NOT a re-entry: re-entering here tested
    neutral (scripts/tp1_retest_check.py, 2 y, 10 markets: confirmed re-entry +0.007R, zone limit −0.016R)."""
    if not s.get("hits") or s["result"] != "open" or s.get("retest_held"):
        return
    sgn = 1 if s["side"] == "BUY" else -1
    risk = abs(s["entry"] - s["stop"])
    depth = (adverse - s["entry"]) * sgn                 # > 0: still above the entry (breakeven not touched)
    if 0 < depth <= RETEST_ZONE_R * risk:
        if s.get("retest_ext") is None or (adverse - s["retest_ext"]) * sgn < 0:
            s["retest_ext"] = adverse
            s["retest_trig"] = b["high"] if sgn > 0 else b["low"]
        return
    if s.get("retest_trig") is not None and (b["close"] - s["retest_trig"]) * sgn > 0:
        s["retest_held"] = b["ts"]
        events.append({"kind": "retest_held", "low": s["retest_ext"], "close": b["close"]})


def retest_text(s: Dict, e: Dict) -> str:
    nxt = s["targets"][len(s["hits"])] if len(s["hits"]) < len(s["targets"]) else None
    return (f"🔁 *Retest held — {s['symbol']} {s['side']}* (runner alive)\n"
            f"After TP1 price came back to {e['low']:g} (entry {s['entry']:g} held, stop at breakeven) and closed back at "
            f"{e['close']:g}." + (f" Next target TP{len(s['hits']) + 1} {nxt:g}." if nxt else "") + "\n"
            "Hold the runner — do NOT add: re-entering a held retest tested neutral (2 y, 10 markets: ≈ 0.0R). "
            "Tracked: does a held retest go on to the next TP more often?")


def _bars_ts(bars: List[Dict]) -> List[Dict]:
    out = []
    for b in bars:
        try:
            t = dt.datetime.fromisoformat(str(b["time"])[:19]).replace(tzinfo=dt.timezone.utc)
            out.append({**b, "ts": t.timestamp()})
        except (KeyError, ValueError):
            continue
    return out


_check_lock = None
LAST_CHECK: Dict[str, Dict] = {}               # per market: bars the last check got (0 = data gap)
_last_fetch: Dict[str, float] = {}
_stepped: set = set()                      # markets that got real bars this check (others: live-price check)
FETCH_EVERY_S = 14 * 60                    # one 15-min-bar fetch per open market per bar


async def check() -> Dict:
    import asyncio
    global _check_lock
    _check_lock = _check_lock or asyncio.Lock()
    if _check_lock.locked():                   # a check is already running → never two at once
        return {"skipped": "check already running"}
    async with _check_lock:
        return await _check()


async def _check() -> Dict:
    from services.flash_card import post
    from services.ohlc_service import fetch_ohlc_raw
    rows = await _load()
    dups = dedupe(rows)
    dups += rescore(rows)                      # one-off: undo the old 72 h cut on recent sniper swings
    dups += repip(rows)                        # one-off: TP1-then-BE wins booked at 0 pips → banked share
    dups += refill(rows)                       # one-off: open records from before real-fill tracking
    dups += seed_missing(rows)                 # one-off: cards that were sent but never recorded
    dups += force_known(rows)                  # owner overrides: count these signals as filled
    dups += apply_ledger(rows)                 # owner's audited TP hits (hold without price data)
    dups += reconcile(rows)                    # owner's full audited book (source of truth, once)
    dups += audit_eurchf(rows)                 # EUR/CHF card details (sent after the audit ran)
    open_rows = [r for r in rows if r["result"] == "open"]
    by_sym: Dict[str, List[Dict]] = {}
    for r in open_rows:
        by_sym.setdefault(r["symbol"], []).append(r)
    posted, closed = [], []
    for sym, sigs in by_sym.items():
        # 15-min bars: the EA pushes M15 (free); 5-min bars were TwelveData-only — 288 credits a day
        # per open market, the reason the daily credits ran out and EUR/CHF never resolved.
        # replay window: 15-min bars cover 3 days; older (swing / re-scored) signals use H1 bars (EA H1 free)
        oldest_h = (time.time() - min(x.get("last_ts", x["sent_at"]) for x in sigs)) / 3600
        interval, n = ("15min", 300) if oldest_h <= 72 else ("1h", int(min(500, oldest_h + 24)))
        if time.time() - _last_fetch.get(sym, 0) < FETCH_EVERY_S:
            continue
        _last_fetch[sym] = time.time()
        try:
            bars = _bars_ts(await fetch_ohlc_raw(sym if "/" in sym or len(sym) != 6 else f"{sym[:3]}/{sym[3:]}",
                                                 interval, n, timezone="UTC"))
        except Exception as e:
            from services import errors
            errors.swallow(f"signal_tracker.check bars {sym}", e)
            bars = []
        LAST_CHECK[sym] = {"t": time.time(), "interval": interval, "bars": len(bars)}
        if not bars:
            continue
        _stepped.add(sym)
        for s in sigs:
            for e in step(s, bars):
                if e["kind"] == "tp":
                    when = dt.datetime.fromtimestamp(s["hits"][-1]["ts"], dt.timezone.utc)
                    if s.get("rescored") and time.time() - s["hits"][-1]["ts"] > 2 * 3600:
                        posted.append({"symbol": sym, "tp": e["tp"], "sent": False, "replayed": True})
                        continue                                 # a replayed old TP: recorded, no late flash card
                    carded = s.setdefault("carded", [])
                    if e["tp"] in carded:
                        continue                                 # this TP's card already went out
                    carded.append(e["tp"])
                    try:                                         # claim BEFORE posting: if the save fails,
                        await _save(rows)                        # no card (never a repeat on the next check)
                    except Exception:
                        carded.remove(e["tp"])
                        posted.append({"symbol": sym, "tp": e["tp"], "sent": False, "reason": "claim not saved"})
                        continue
                    r = await post(s["symbol"], s["side"], s["entry"], e["price"], when,
                                   key=f"sig:{s['id']}:tp{e['tp']}")
                    posted.append({"symbol": sym, "tp": e["tp"], "sent": r.get("sent")})
                elif e["kind"] == "retest_held":
                    if not (s.get("rescored") and time.time() - s["retest_held"] > 2 * 3600):   # no late replays
                        try:
                            from services.owner_notify import send as _send
                            await _send(retest_text(s, e))
                        except Exception:
                            pass
                elif e["kind"] in ("closed", "expired"):
                    closed.append({"symbol": sym, "result": e["result"], "pips": s["pips"]})
                    from services import snapshots
                    await snapshots.close(s)
    for s in [r for r in rows if r["result"] == "open" and r["symbol"] not in _stepped]:
        try:
            px = await _last_price(s["symbol"])
        except Exception:
            px = None
        for e in spot_step(s, px):
            if e["kind"] == "tp" and e["tp"] not in s.setdefault("carded", []):
                s["carded"].append(e["tp"])
                try:
                    await _save(rows)
                except Exception:
                    s["carded"].remove(e["tp"])
                    continue
                r = await post(s["symbol"], s["side"], s["entry"], e["price"],
                               dt.datetime.now(dt.timezone.utc), key=f"sig:{s['id']}:tp{e['tp']}")
                posted.append({"symbol": s["symbol"], "tp": e["tp"], "sent": r.get("sent"), "via": "live price"})
            elif e["kind"] in ("closed", "expired"):
                closed.append({"symbol": s["symbol"], "result": e["result"], "pips": s["pips"], "via": "live price"})
    _stepped.clear()
    partials = await partial_alerts([r for r in rows if r["result"] == "open"])
    if open_rows or dups:
        await _save(rows)
    return {"open": sum(1 for r in rows if r["result"] == "open"), "flash_cards": posted, "closed": closed,
            "partials": partials}


Z_PARTIAL = float(config("PARTIAL_Z", default="2.0"))


def partial_due(s: Dict, z: Optional[float], last: Optional[float]) -> bool:
    """The 1h z-score reached the OPPOSITE extreme of a winning open trade → bank partials:
    a SELL is in profit and price is now oversold (z ≤ −2); a BUY in profit and overbought."""
    if z is None or last is None or not s.get("filled") or s.get("partial_alerted"):
        return False
    sgn = 1 if s["side"] == "BUY" else -1
    in_profit = (last - s["entry"]) * sgn > 0
    return in_profit and z * sgn >= Z_PARTIAL


async def _free_z(symbol: str, window: int = 20) -> Optional[Dict]:
    """1h z-score from FREE closes (EA bars, then the pool) for a market the hourly scan does not watch
    (NZD/USD, EUR/NZD, EUR/CHF… were never scanned, so their overbought / oversold alert could not fire)."""
    try:
        from intraday.engine import z_at
        from services import broker_feed
        from services.intraday_service import _payload_closes
        from services.price_pool import alt_values
        sym = symbol if "/" in symbol or len(symbol) != 6 else f"{symbol[:3]}/{symbol[3:]}"
        for f in (broker_feed.td_values, alt_values):
            c = _payload_closes(await f(sym, "1h", 60))
            if c and len(c) > window:
                return {"z": z_at(c, -1, window), "last_close": c[-1], "ok": True}
    except Exception:
        pass
    return None


async def partial_alerts(open_rows: List[Dict]) -> List[Dict]:
    zs: Dict[str, Dict] = {}
    try:
        from services import intraday_service as isvc
        if time.time() - isvc.LAST_SCAN.get("t", 0) <= 75 * 60:
            zs = {str(b.get("symbol", "")).upper().replace("/", ""): b for b in isvc.LAST_SCAN.get("results") or []
                  if b.get("ok")}
    except Exception:
        zs = {}
    for s in open_rows:                                  # every open trade gets its overbought / oversold check
        k = s["symbol"].upper().replace("/", "")
        if k not in zs and s.get("filled") and not s.get("partial_alerted"):
            got = await _free_z(s["symbol"])
            if got:
                zs[k] = got
    out = []
    for s in open_rows:
        b = zs.get(s["symbol"].upper().replace("/", ""))
        if not b:
            continue
        z, last = b.get("z"), b.get("last_close")
        if not partial_due(s, z, last):
            continue
        p = round(_pips(s["symbol"], s["side"], s["entry"], last), 1)
        text = (f"🎯 *Close partials — {s['symbol']} {s['side']}* (+{p} pips from {s['entry']})\n"
                f"1h z-score {z:+.2f} → {'oversold' if z < 0 else 'overbought'} in the trade's favour. Optional: bank 50 %, "
                f"stop to entry. Tested (2 y, 10 markets): banking here is neutral (−0.005R) — it trims risk, not edge; "
                f"near TP2 a stretch does NOT mean a stall (stalls 24 % vs 27 %).")
        try:
            from services.realtime import alert_once
            sent = await alert_once(f"partial:{s['id']}", text, ttl_hours=72)
        except Exception:
            sent = False
        s["partial_alerted"] = True
        out.append({"symbol": s["symbol"], "side": s["side"], "z": z, "pips": p, "sent": sent})
    return out


def review_text(rows: List[Dict], days: int = 14, now: Optional[float] = None) -> str:
    """/signals — every tracked signal of the last ``days``: fill state, targets hit, result, pips."""
    now = now or time.time()
    rows = [r for r in rows if r.get("id") != "audit-marker"]
    recent = sorted([r for r in rows if r.get("sent_at", 0) >= now - days * 86400],
                    key=lambda r: r["sent_at"])
    s = summarise([r for r in rows if r.get("sent_at", 0) >= now - days * 86400])
    lines = [f"📋 Signals, last {days} days: {len(recent)} · open {s['open']} (past TP1 {s['running_tp']}) · "
             f"W {s['wins']} / L {s['losses']} / BE {s['breakeven']} · TP hits {s['tp_hits']} · unfilled {s['unfilled']} · "
             f"{s['pips']:+} pips"
             + (f" · win rate {s['win_rate_pct']}%" if s.get("win_rate_pct") is not None else "")]
    ct = s.get("ccy_trend") or {}
    if any(v["win"] or v["loss"] for v in ct.values()):
        lines.append("🧭 Currency-trend flag (closed): " + " · ".join(
            f"{k} trend {v['win']}W/{v['loss']}L {v['pips']:+} pips" for k, v in ct.items())
            + " — decides whether it becomes a filter (~30–60 tagged trades)")
    icon = {"open": "🟡", "win": "✅", "loss": "❌", "breakeven": "➖", "unfilled": "⌛", "duplicate": "♊", "void": "🚫"}
    for r in recent[-25:]:
        when = time.strftime("%d %b %H:%M", time.gmtime(r["sent_at"]))
        state = r["result"]
        if state == "open":
            state = "open · " + ("filled" if r.get("filled") else "⏳ limit not filled")
            left = hold_hours(r) - (now - r["sent_at"]) / 3600
            state += f" · {left / 24:.1f} d left"
        hits = ",".join(f"TP{h['tp']}" for h in r.get("hits") or [])
        if r["result"] == "open" and r.get("hits"):
            hits += f" (banked {banked_pips(r):+} pips)"
        if r.get("rescored") and r.get("old_result"):
            state += f" · re-scored (was {r.get('old_result')} {r.get('old_pips')})"
        nm = near_miss(r)
        if nm and r["result"] in ("open", "win", "breakeven"):
            state += f" · {nm}"
        lines.append(f"{icon.get(r['result'], '•')} `{str(r.get('id', ''))[:6]}` {when} {r['symbol']} {r['side']} @ {r['entry']:g} SL {r['stop']:g} "
                     f"· {state}" + (f" · {hits}" if hits else "")
                     + (f" · {r['pips']:+} pips" if r.get("pips") is not None else "") + f" · {r['source']}"
                     + (" · ✍️ audited" if r.get("manual") else "")
                     + (" · 🔁 retest held" if r.get("retest_held") else "")
                     + (" · ⚠️ against the quote's trend" if (r.get("ccy_trend") or {}).get("against_quote") else ""))
    gaps = [f"{k} {v['bars']} bars ({v['interval']})" for k, v in LAST_CHECK.items()
            if v["bars"] == 0 and now - v["t"] < 3600]
    if gaps:
        lines.append("⚠️ No bars on the last check for: " + ", ".join(gaps) + " — those trades can't move until data "
                     "arrives (EA sync key / free pool). Use /signal tp or /signal close to record them.")
    lines.append("Fix a record: /signal tp ID|PAIR N · /signal close ID|PAIR win|loss|be [pips] · /signal void ID")
    return "\n".join(lines)


def summarise(rows: List[Dict]) -> Dict:
    rows = [r for r in rows if r.get("id") != "audit-marker"]
    done = [r for r in rows if r["result"] in ("win", "loss", "breakeven")]
    w = [r for r in done if r["result"] == "win"]
    l_ = [r for r in done if r["result"] == "loss"]
    be = [r for r in done if r["result"] == "breakeven"]
    decided = len(w) + len(l_)
    by_src: Dict[str, Dict] = {}
    for r in done:
        b = by_src.setdefault(r["source"], {"win": 0, "loss": 0, "breakeven": 0, "pips": 0.0})
        b[r["result"]] += 1
        b["pips"] = round(b["pips"] + (r["pips"] or 0), 1)
    return {"signals": len(rows), "open": sum(1 for r in rows if r["result"] == "open"),
            "unfilled": sum(1 for r in rows if r["result"] == "unfilled"),
            "running_tp": sum(1 for r in rows if r["result"] == "open" and r.get("hits")),
            "tp_hits": sum(len(r.get("hits") or []) for r in rows if r["result"] in ("open", "win", "breakeven")),
            "banked_open_pips": round(sum(banked_pips(r) for r in rows if r["result"] == "open" and r.get("hits")), 1),
            "closed": len(done), "wins": len(w), "losses": len(l_), "breakeven": len(be),
            "win_rate_pct": round(100 * len(w) / decided, 1) if decided else None,
            "pips": round(sum(r["pips"] or 0 for r in done), 1), "by_source": by_src,
            # owner's currency-trend rule (flag only): closed results WITH vs AGAINST a currency's trend
            "ccy_trend": {k: {"win": sum(1 for r in done if (r.get("ccy_trend") or {}).get("against_quote") is flag
                                         and r["result"] == "win"),
                              "loss": sum(1 for r in done if (r.get("ccy_trend") or {}).get("against_quote") is flag
                                          and r["result"] == "loss"),
                              "pips": round(sum(r["pips"] or 0 for r in done
                                                if (r.get("ccy_trend") or {}).get("against_quote") is flag), 1)}
                          for k, flag in (("with", False), ("against", True))},
            # forward record of the owner's "TP1 → retest held → continue" pattern: did the next TP follow?
            "retests": {"held": sum(1 for r in rows if r.get("retest_held")),
                        "next_tp": sum(1 for r in rows if r.get("retest_held") and any(
                            h.get("ts", 0) > r["retest_held"] for h in r.get("hits") or [])),
                        "failed": sum(1 for r in rows if r.get("retest_held") and r["result"] in ("win", "breakeven")
                                      and not any(h.get("ts", 0) > r["retest_held"] for h in r.get("hits") or []))}}


async def stats() -> Dict:
    return summarise(await _load())


def to_cases(rows: List[Dict]) -> List[Dict]:
    """Closed signals with council votes → agent-grading cases (TP1 first = held, stop first = broke).
    Sniper shots are graded from their own LiveCase rows already, so they are skipped here."""
    out = []
    for r in rows:
        if r.get("source") == "sniper" or not r.get("votes"):
            continue
        if r["hits"]:
            out.append({"outcome": "held", "votes": r["votes"], "source": f"tracker:{r['source']}", "case_id": r["id"],
                        "t": r.get("closed_at")})
        elif r["result"] == "loss":
            out.append({"outcome": "broke", "votes": r["votes"], "source": f"tracker:{r['source']}", "case_id": r["id"],
                        "t": r.get("closed_at")})
    return out


async def scoring_cases() -> List[Dict]:
    try:
        return to_cases(await _load())
    except Exception:
        return []


def period_summary(rows: List[Dict], since_ts: float) -> Dict:
    return summarise([r for r in rows if (r.get("closed_at") or 0) >= since_ts])


def report_lines(s: Dict) -> List[str]:
    if not s.get("closed"):
        return ["📡 Signals followed: none closed in this period."]
    lines = [f"📡 *Signals followed* (every card we sent, checked on live prices): {s['closed']} closed · "
             f"✅ {s['wins']} · ❌ {s['losses']} · ➖ {s['breakeven']} · win rate "
             f"{s['win_rate_pct'] if s['win_rate_pct'] is not None else '—'}% · {s['pips']:+,.1f} pips"]
    if s.get("by_source"):
        lines.append("By engine: " + " · ".join(f"{k} {v['win']}W/{v['loss']}L/{v['breakeven']}BE ({v['pips']:+,.1f}p)"
                                                for k, v in s["by_source"].items()))
    return lines
