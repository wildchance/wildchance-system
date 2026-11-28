"""Milestones — the 10-year roadmap, measured. Skills and features unlock as we achieve them.

data/milestones.json lists milestones in order. 'always' is achieved; 'auto' ones are measured
from live data (EA journal, triple-barrier labels, gold weekly paper ledger); 'owner' ones are
confirmed by the owner (/milestone done M4). A milestone counts only when every earlier one is
achieved — the roadmap is climbed in order.
"""

from __future__ import annotations

import json
import os
from typing import Dict, List, Optional

PATH = "data/milestones.json"
DONE_KEY = "milestones_done"


def load(path: str = PATH) -> List[Dict]:
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return json.load(f).get("milestones", [])


def check_auto(chk: Dict, m: Dict) -> Dict:
    """Pure: progress of an 'auto' milestone from metrics ``m``. Returns {ok, progress, missing}."""
    parts, missing = [], []

    def need(cur, target, label, higher=True):
        cur = cur or 0
        ok = cur >= target if higher else (cur <= target and m.get("ea_trades", 0) > 0)
        parts.append(min(1.0, (cur / target) if higher and target else (1.0 if ok else 0.0)))
        if not ok:
            missing.append(f"{label} {cur if not isinstance(cur, float) else round(cur, 2)} / "
                           f"{'≥' if higher else '≤'} {target}")
    if "ea_trades" in chk:
        need(m.get("ea_trades"), chk["ea_trades"], "EA trades")
    if "labels" in chk:
        need(m.get("labels"), chk["labels"], "labelled setups")
    if "pf" in chk:
        need(m.get("pf"), chk["pf"], "profit factor")
    if "max_dd_pct" in chk:
        need(m.get("max_dd_pct"), chk["max_dd_pct"], "max drawdown %", higher=False)
    if "gold_weekly_trades" in chk:
        need(m.get("gold_weekly_trades"), chk["gold_weekly_trades"], "gold weekly paper trades")
    if "gold_weekly_pf" in chk:
        need(m.get("gold_weekly_pf"), chk["gold_weekly_pf"], "gold weekly PF")
    return {"ok": not missing, "progress": round(100 * sum(parts) / len(parts)) if parts else 0, "missing": missing}


def evaluate(ms: List[Dict], metrics: Dict, done: List[str]) -> List[Dict]:
    """Status per milestone, in order; one is achieved only if all earlier ones are."""
    out, chain = [], True
    for x in ms:
        chk = x.get("check") or {}
        if chk.get("type") == "always":
            st = {"ok": True, "progress": 100, "missing": []}
        elif chk.get("type") == "auto":
            st = check_auto(chk, metrics)
        else:
            st = {"ok": x["id"] in done, "progress": 100 if x["id"] in done else 0,
                  "missing": [] if x["id"] in done else ["owner confirms: /milestone done " + x["id"]]}
        achieved = chain and st["ok"]
        chain = chain and st["ok"]
        out.append({**x, **st, "achieved": achieved})
    return out


def unlocked(status: List[Dict]) -> List[str]:
    return [u for s in status if s["achieved"] for u in s.get("unlocks", [])]


def is_unlocked(status: List[Dict], name: str) -> bool:
    return name in unlocked(status)


async def metrics() -> Dict:
    m: Dict = {}
    try:
        from services import stats_pack, trade_journal as tj
        s = tj.summarise(await tj.rows_since(None))
        m["ea_trades"] = s.get("trades", 0)
        m["pf"] = s.get("profit_factor")
        dd = abs(stats_pack.max_drawdown(s.get("equity_curve") or []))
        bal = None
        try:                                              # the EA's latest account snapshot (bridge)
            from routes import bridge
            bals = [float(a.get("balance") or 0) for a in bridge._accounts.values()]
            bal = max(bals) if bals and max(bals) > 0 else None
        except Exception:
            pass
        from decouple import config
        bal = bal or float(config("MILESTONE_ACCOUNT_SIZE", default="5000"))
        m["max_dd_pct"] = round(100 * dd / bal, 2)
    except Exception:
        pass
    try:
        from services import triple_barrier as tb
        m["labels"] = len(await tb.cached_labels())
    except Exception:
        pass
    try:
        from services import data_store, gold_weekly_swing as gw
        st, _ = await data_store.get(gw.KEY)
        rec = gw.record((st or {}).get("closed") or [])
        m["gold_weekly_trades"], m["gold_weekly_pf"] = rec.get("n", 0), rec.get("pf")
    except Exception:
        pass
    return m


async def status() -> List[Dict]:
    from services import data_store
    done, _ = await data_store.get(DONE_KEY)
    return evaluate(load(), await metrics(), list(done or []))


async def mark_done(mid: str) -> Dict:
    from services import data_store
    ms = {x["id"]: x for x in load()}
    if mid not in ms or (ms[mid].get("check") or {}).get("type") != "owner":
        return {"ok": False, "reason": f"{mid} is not an owner-confirmed milestone"}
    done, _ = await data_store.get(DONE_KEY)
    done = sorted(set(list(done or []) + [mid]))
    await data_store.put(DONE_KEY, done)
    return {"ok": True, "done": done}


def text(st: List[Dict]) -> str:
    lines = ["🗺 WildChance 10-year roadmap"]
    nxt: Optional[Dict] = next((s for s in st if not s["achieved"]), None)
    for s in st:
        icon = "✅" if s["achieved"] else ("▶️" if s is nxt else "🔒")
        lines.append(f"{icon} {s['id']} ({s['year']}) {s['title']}" + ("" if s["achieved"] else f" — {s['progress']}%"))
    if nxt:
        lines.append(f"Next: {nxt['id']} — " + ("; ".join(nxt["missing"]) or "in progress"))
        lines.append("Unlocks: " + ", ".join(nxt.get("unlocks", [])))
    lines.append("Unlocked skills/features: " + (", ".join(unlocked(st)) or "—"))
    return "\n".join(lines)
