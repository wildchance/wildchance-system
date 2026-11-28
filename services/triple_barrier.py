"""Triple-barrier labels for every EA setup (ml4t triple-barrier skill).

Each setup the EA logged (entered OR blocked) is replayed on the H1 bars that came AFTER it:

    upper barrier   TP1 = entry ± TP_R × |entry − stop|   (EA default 1R)
    lower barrier   the setup's own stop
    vertical        MAX_HOLD_H hours

    +1 TP1 first · −1 stop first · 0 timed out
    a bar touching both → stop first (conservative tie rule)
    not enough bars yet → left unlabelled (censored, never called a timeout)

What it is used for:
  • base rate     P(TP1 first) per market + side (Laplace) → the council's probability now
                  starts from what this market actually does, not a flat 50 %
  • gate value    TP1-first rate of setups each filter BLOCKED vs the ones ENTERED — shows
                  whether the council / chop / spread filters are saving or costing trades
"""

from __future__ import annotations

import time
from typing import Dict, List, Optional, Tuple

from decouple import config

TP_R = float(config("TB_TP_R", default="1.0"))
MAX_HOLD_H = int(config("TB_MAX_HOLD_H", default="48"))
MIN_N = int(config("TB_MIN_N", default="10"))           # labels before a base rate is trusted
KEY = "tb_labels"


def label(side: str, entry: float, stop: float, bars: List[Dict], tp_r: float = TP_R,
          max_hold: int = MAX_HOLD_H) -> Optional[Tuple[int, int]]:
    """(label, bars_used) from bars AFTER the setup (oldest first), or None when censored."""
    risk = abs(entry - stop)
    if risk <= 0 or not bars:
        return None
    buy = str(side).upper() in ("BUY", "LONG")
    tp = entry + risk * tp_r if buy else entry - risk * tp_r
    for i, b in enumerate(bars[:max_hold], 1):
        hit_sl = b["low"] <= stop if buy else b["high"] >= stop
        hit_tp = b["high"] >= tp if buy else b["low"] <= tp
        if hit_sl:                                   # stop first on a tie
            return -1, i
        if hit_tp:
            return 1, i
    return (0, max_hold) if len(bars) >= max_hold else None


def base_rate(labels: List[Dict], symbol: str, side: str) -> Optional[Dict]:
    """Laplace P(TP1 first) for one market + side; timeouts count as not-TP1."""
    rows = [x for x in labels if x["symbol"] == symbol and x["side"] == side]
    if len(rows) < MIN_N:
        return None
    wins = sum(1 for x in rows if x["label"] == 1)
    return {"p": round((wins + 1) / (len(rows) + 2), 3), "n": len(rows)}


def gate_value(labels: List[Dict]) -> Dict[str, Dict]:
    """TP1-first rate by what happened to the setup (ENTERED, COUNCIL, CHOP-TRAP, …)."""
    out: Dict[str, Dict] = {}
    for x in labels:
        g = out.setdefault(x.get("reason") or "OTHER", {"n": 0, "tp1": 0, "stop": 0, "timeout": 0})
        g["n"] += 1
        g[{1: "tp1", -1: "stop", 0: "timeout"}[x["label"]]] += 1
    for g in out.values():
        g["tp1_rate"] = round(g["tp1"] / g["n"], 3)
    return out


async def _h1(symbol: str, n: int = 600) -> List[Dict]:
    """Oldest-first H1 bars {t, high, low}: EA broker bars (any age), else the free pool."""
    out: List[Dict] = []
    try:
        from database.db import AsyncSessionLocal
        from services import broker_feed
        async with AsyncSessionLocal() as db:
            rows = await broker_feed.recent(db, broker_feed.canon(symbol), "H1", n)
        for r in rows or []:
            import datetime as _dt
            ts = r.ts if r.ts.tzinfo else r.ts.replace(tzinfo=_dt.timezone.utc)
            out.append({"t": ts.timestamp(), "high": r.high, "low": r.low})
    except Exception:
        out = []
    if len(out) < 48:
        try:
            import datetime as dt
            from services.price_pool import alt_values
            d = await alt_values(symbol, "1h", n)
            out = []
            for v in (d or {}).get("values") or []:
                ts = dt.datetime.fromisoformat(str(v["datetime"])).replace(tzinfo=dt.timezone.utc).timestamp()
                out.append({"t": ts, "high": float(v["high"]), "low": float(v["low"])})
        except Exception:
            out = []
    return sorted(out, key=lambda b: b["t"])


async def run() -> Dict:
    """Label every resolvable EA setup not labelled yet; keep the newest 5,000 labels."""
    from services import data_store, ea_setups
    v, _ = await data_store.get(ea_setups.KEY)
    setups = list(v or [])
    have, _ = await data_store.get(KEY)
    labels = list(have or [])
    done = {x["id"] for x in labels}
    todo = [s for s in setups if s.get("entry") and s.get("stop") and s.get("symbol")
            and f"{s['symbol']}:{s.get('side')}:{s.get('t')}:{s.get('entry')}" not in done
            and time.time() - float(s.get("t") or 0) > 3600]
    bars: Dict[str, List[Dict]] = {}
    new = censored = 0
    for s in todo:
        sym = str(s["symbol"]).upper().split(".")[0]
        if sym not in bars:
            bars[sym] = await _h1(sym)
        after = [b for b in bars[sym] if b["t"] >= float(s["t"]) + 3600]   # next FULL bar onwards
        try:
            res = label(s.get("side"), float(s["entry"]), float(s["stop"]), after)
        except (TypeError, ValueError):
            res = None
        if res is None:
            censored += 1
            continue
        labels.append({"id": f"{s['symbol']}:{s.get('side')}:{s.get('t')}:{s.get('entry')}", "symbol": sym,
                       "side": str(s.get("side")).upper(), "setup": s.get("setup"), "reason": s.get("reason"),
                       "label": res[0], "bars": res[1], "t": s.get("t")})
        new += 1
    labels = labels[-5000:]
    if new:
        await data_store.put(KEY, labels)
        _cache.update(t=0.0)
    return {"labelled_now": new, "censored": censored, "total": len(labels), "gate_value": gate_value(labels)}


_cache: Dict = {"t": 0.0, "v": []}


async def cached_labels() -> List[Dict]:
    if time.time() - _cache["t"] < 3600:
        return _cache["v"]
    try:
        from services import data_store
        v, _ = await data_store.get(KEY)
        _cache.update(t=time.time(), v=list(v or []))
    except Exception:
        _cache.update(t=time.time())
    return _cache["v"]


def text(r: Dict) -> str:
    g = r.get("gate_value") or {}
    lines = [f"🎯 Triple-barrier labels: {r.get('total', 0)} setups (+{r.get('labelled_now', 0)} now)"]
    for k, v in sorted(g.items(), key=lambda kv: -kv[1]["n"]):
        lines.append(f"• {k}: {v['n']} · TP1 first {round(100 * v['tp1_rate'])}% · stop {v['stop']} · timeout {v['timeout']}")
    ent = g.get("ENTERED")
    for k, v in g.items():
        if k != "ENTERED" and ent and v["n"] >= MIN_N and v["tp1_rate"] > ent["tp1_rate"] + 0.1:
            lines.append(f"⚠️ {k} blocks setups that hit TP1 more often than the ones entered — review that filter")
    return "\n".join(lines)
