"""BTC Level-3 order flow — every individual order on Bitstamp's public feed (free, no key).

Feed: wss://ws.bitstamp.net  channels live_orders_btcusd (order_created / order_changed /
order_deleted, each with its own id) + live_trades_btcusd (fills with both order ids).
Start-up snapshot: /api/v2/order_book/btcusd/?group=2 (each resting order with its id),
re-synced every RESYNC_S so a missed message cannot leave ghost orders.

What it measures (rolling WINDOW_S):
  walls        resting size per $BUCKET within ±WALL_BAND_PCT of price; a wall is ≥ WALL_X ×
               the median bucket AND made of orders older than MIN_AGE_S (fresh size is unproven)
  spoofing     big orders (≥ BIG_BTC) placed within ±0.5 % of price and pulled within
               SPOOF_S without a single fill — fake walls, per side
  absorption   aggressive selling into a bid level that does not give way (low holds within
               0.05 %) = bid absorption (bullish); the mirror for asks
  aggression   taker buy vs sell volume (trade type 0 = buy aggressor)
  depth        bid vs ask size within ±0.5 %

Council agent 'orderflow' (BTCUSD only): FOR / AGAINST from the combined score, abstains when
the stream is stale or the read is mixed. Graded and muted like every other agent.
"""

from __future__ import annotations

import asyncio
import json
import statistics
import time
from collections import deque
from typing import Deque, Dict, List, Optional, Tuple

from decouple import config

ENABLED = str(config("L3_BTC_ENABLED", default="true")).lower() in ("1", "true", "yes", "on")
WS_URL = "wss://ws.bitstamp.net"
SNAP_URL = "https://www.bitstamp.net/api/v2/order_book/btcusd/?group=2"
WINDOW_S = 300
RESYNC_S = 600
BUCKET = 50.0
WALL_BAND_PCT = 1.5
WALL_X = 4.0
MIN_AGE_S = 60
BIG_BTC = float(config("L3_BIG_BTC", default="10.0"))   # market makers re-quote 0.1-5 BTC all day
SPOOF_S = 30
SPOOF_MIN_LIFE_S = 2.0       # it must have SAT in the book (been seen) before being pulled
MIN_TAKER_BTC = float(config("L3_MIN_TAKER_BTC", default="3.0"))   # below this, aggression is noise
STALE_S = 120
VOTE_MIN = float(config("L3_VOTE_MIN", default="0.35"))


class Book:
    """Order-by-order book: id → [side 'B'|'S', price, amount, created_ts, filled]."""

    def __init__(self) -> None:
        self.orders: Dict[str, List] = {}
        self.trades: Deque[Tuple[float, float, float, int]] = deque()   # (ts, price, amount, type 0=buy aggr)
        self.pulled: Deque[Tuple[float, str, float, float]] = deque()   # (ts, side, price, amount) spoof-like
        self.last_price: Optional[float] = None
        self.last_event = 0.0

    # ── feed ──
    def snapshot(self, bids: List, asks: List, now: float) -> None:
        self.orders = {}
        for side, rows in (("B", bids), ("S", asks)):
            for p, a, oid in rows:
                self.orders[str(oid)] = [side, float(p), float(a), now - MIN_AGE_S, False]
        if bids and asks:
            self.last_price = (float(bids[0][0]) + float(asks[0][0])) / 2

    def on(self, event: str, d: Dict, now: Optional[float] = None) -> None:
        now = now or time.time()
        self.last_event = now
        oid = str(d.get("id"))
        if event == "order_created":
            self.orders[oid] = ["B" if int(d.get("order_type", 0)) == 0 else "S",
                                float(d["price"]), float(d["amount"]), now, False]
        elif event == "order_changed":
            o = self.orders.get(oid)
            if o:
                o[1], o[2] = float(d["price"]), float(d["amount"])
                if float(d.get("amount_traded") or 0) > 0:
                    o[4] = True
        elif event == "order_deleted":
            o = self.orders.pop(oid, None)
            if (o and not o[4] and o[2] >= BIG_BTC and SPOOF_MIN_LIFE_S <= now - o[3] <= SPOOF_S
                    and self.near(o[1], 0.3)):
                self.pulled.append((now, o[0], o[1], o[2]))
        elif event == "trade":
            p, a = float(d["price"]), float(d["amount"])
            self.last_price = p
            self.trades.append((now, p, a, int(d.get("type", 0))))
            for k in ("buy_order_id", "sell_order_id"):
                o = self.orders.get(str(d.get(k)))
                if o:
                    o[4] = True
        self._trim(now)

    def _trim(self, now: float) -> None:
        cut = now - WINDOW_S
        while self.trades and self.trades[0][0] < cut:
            self.trades.popleft()
        while self.pulled and self.pulled[0][0] < cut:
            self.pulled.popleft()

    def near(self, price: float, pct: float) -> bool:
        return bool(self.last_price) and abs(price / self.last_price - 1) * 100 <= pct

    # ── reads ──
    def walls(self, now: Optional[float] = None) -> Dict[str, List[Dict]]:
        now = now or time.time()
        if not self.last_price:
            return {"bids": [], "asks": []}
        buckets: Dict[Tuple[str, float], float] = {}
        for side, p, a, t0, _ in self.orders.values():
            if self.near(p, WALL_BAND_PCT) and now - t0 >= MIN_AGE_S:
                k = (side, round(round(p / BUCKET) * BUCKET, 6))
                buckets[k] = buckets.get(k, 0.0) + a
        if not buckets:
            return {"bids": [], "asks": []}
        med = statistics.median(buckets.values()) or 1e-9
        out = {"bids": [], "asks": []}
        for (side, lvl), size in buckets.items():
            if size >= WALL_X * med:
                out["bids" if side == "B" else "asks"].append({"price": lvl, "btc": round(size, 2),
                                                               "x_median": round(size / med, 1)})
        out["bids"].sort(key=lambda w: -w["price"])
        out["asks"].sort(key=lambda w: w["price"])
        return {k: v[:3] for k, v in out.items()}

    def read(self, now: Optional[float] = None) -> Dict:
        now = now or time.time()
        self._trim(now)
        stale = now - self.last_event > STALE_S
        buy = sum(a for _, _, a, ty in self.trades if ty == 0)
        sell = sum(a for _, _, a, ty in self.trades if ty == 1)
        aggr = (buy - sell) / (buy + sell) if buy + sell else 0.0
        aggr *= min(1.0, (buy + sell) / MIN_TAKER_BTC)           # thin tape → weak read
        bid_d = sum(o[2] for o in self.orders.values() if o[0] == "B" and self.near(o[1], 0.5))
        ask_d = sum(o[2] for o in self.orders.values() if o[0] == "S" and self.near(o[1], 0.5))
        depth = (bid_d - ask_d) / (bid_d + ask_d) if bid_d + ask_d else 0.0
        sp_b = sum(a for _, s, _, a in self.pulled if s == "B")
        sp_a = sum(a for _, s, _, a in self.pulled if s == "S")
        absorb = self._absorption()
        # spoofed bids make the bid depth look better than it is (and vice versa): discount it
        spoof_adj = (sp_a - sp_b) / (sp_a + sp_b + bid_d + ask_d) if (sp_a + sp_b) else 0.0
        score = 0.4 * aggr + 0.25 * depth + 0.35 * absorb + 0.25 * spoof_adj
        return {"stale": stale, "price": self.last_price, "orders": len(self.orders),
                "taker_buy_btc": round(buy, 3), "taker_sell_btc": round(sell, 3), "aggression": round(aggr, 2),
                "depth_imbalance": round(depth, 2), "absorption": round(absorb, 2),
                "spoof_bids_btc": round(sp_b, 2), "spoof_asks_btc": round(sp_a, 2),
                "score": round(max(-1.0, min(1.0, score)), 2), "walls": self.walls(now)}

    def _absorption(self) -> float:
        """+1: heavy taker selling while the low held (bids absorbing); −1: the mirror."""
        if len(self.trades) < 20 or sum(a for _, _, a, _ in self.trades) < MIN_TAKER_BTC:
            return 0.0
        prices = [p for _, p, _, _ in self.trades]
        lo, hi, last = min(prices), max(prices), prices[-1]
        sell = sum(a for _, _, a, ty in self.trades if ty == 1)
        buy = sum(a for _, _, a, ty in self.trades if ty == 0)
        tot = buy + sell
        if not tot:
            return 0.0
        held_low = (last - lo) / last * 100 <= 0.05 or last >= lo * 1.0005
        held_high = (hi - last) / last * 100 <= 0.05 or last <= hi * 0.9995
        if sell / tot >= 0.65 and held_low and last >= prices[0]:
            return min(1.0, (sell / tot - 0.5) * 2)
        if buy / tot >= 0.65 and held_high and last <= prices[0]:
            return -min(1.0, (buy / tot - 0.5) * 2)
        return 0.0


BOOK = Book()
_task: Dict = {"t": None, "status": "idle", "since": None}


async def _snapshot() -> None:
    import httpx
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.get(SNAP_URL)
    d = r.json()
    BOOK.snapshot(d.get("bids") or [], d.get("asks") or [], time.time())


async def _stream() -> None:
    import websockets
    backoff = 2
    while True:
        try:
            await _snapshot()
            async with websockets.connect(WS_URL, max_size=2 ** 24, ping_interval=20) as ws:
                for ch in ("live_orders_btcusd", "live_trades_btcusd"):
                    await ws.send(json.dumps({"event": "bts:subscribe", "data": {"channel": ch}}))
                _task.update(status="live", since=time.time())
                backoff, resync_at = 2, time.time() + RESYNC_S
                async for raw in ws:
                    m = json.loads(raw)
                    ev = m.get("event")
                    if ev == "bts:request_reconnect":
                        break
                    if ev in ("order_created", "order_changed", "order_deleted", "trade"):
                        BOOK.on(ev, m.get("data") or {})
                    if time.time() >= resync_at:
                        await _snapshot()
                        resync_at = time.time() + RESYNC_S
        except asyncio.CancelledError:
            raise
        except Exception as e:
            _task.update(status=f"reconnecting ({type(e).__name__})")
        await asyncio.sleep(backoff)
        backoff = min(60, backoff * 2)


def start() -> None:
    """Called from the app's startup (one stream per process)."""
    if not ENABLED or _task["t"] is not None:
        return
    _task["t"] = asyncio.get_running_loop().create_task(_stream())
    _task["status"] = "starting"


async def stop() -> None:
    t = _task.get("t")
    if t:
        t.cancel()
        _task["t"] = None


def status() -> Dict:
    r = BOOK.read()
    return {"enabled": ENABLED, "stream": _task["status"], **r}


def vote(r: Optional[Dict], side: str) -> Tuple[int, str]:
    if not r or r.get("stale") or r.get("price") is None:
        return 0, "order flow offline"
    want = 1 if side == "BUY" else -1
    s = r["score"]
    why = (f"L3 score {s:+.2f} (aggr {r['aggression']:+.2f}, depth {r['depth_imbalance']:+.2f}, "
           f"absorb {r['absorption']:+.2f}, spoof {r['spoof_bids_btc']}/{r['spoof_asks_btc']} BTC)")
    if abs(s) < VOTE_MIN:
        return 0, why
    return (1 if s * want > 0 else -1), why


def text(r: Dict) -> str:
    if r.get("price") is None:
        return f"📊 BTC order flow: {r.get('stream')} — no data yet"
    w = r["walls"]
    fmt = lambda ws: ", ".join(f"{x['price']:,.0f} ({x['btc']} BTC, {x['x_median']}×)" for x in ws) or "none"
    tone = "🟢 buyers in control" if r["score"] >= VOTE_MIN else "🔴 sellers in control" if r["score"] <= -VOTE_MIN \
        else "⚪ balanced"
    return "\n".join([
        f"📊 BTC Level-3 order flow (Bitstamp, last 5 min) · {r['price']:,.2f} · {tone} ({r['score']:+.2f})",
        f"Takers: buy {r['taker_buy_btc']} / sell {r['taker_sell_btc']} BTC · depth ±0.5 % {r['depth_imbalance']:+.2f}",
        f"Absorption {r['absorption']:+.2f} · spoofed (pulled < {SPOOF_S}s, unfilled): bids {r['spoof_bids_btc']} / "
        f"asks {r['spoof_asks_btc']} BTC",
        f"Bid walls: {fmt(w['bids'])}", f"Ask walls: {fmt(w['asks'])}",
        f"Stream: {r.get('stream')} · {r['orders']} resting orders tracked"])
