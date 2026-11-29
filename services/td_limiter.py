"""TwelveData rate limiter + response cache, installed once at the HTTP layer.

Root cause it fixes (Render log): ``TwelveData error 429: You have run out of API
credits for the current minute. 10 API credits were used, with the current limit
being 8.`` The free plan allows 8 requests/minute (and ~800/day), while the scans
fired dozens at once — gold usually lost the race, so gold endpoints returned 502.

``install()`` wraps ``httpx.AsyncClient.send`` (every async call site) and exposes
``acquire_sync()`` for the urllib call in the scraper. For api.twelvedata.com only:
  • CACHE   identical requests are served from memory within a TTL by interval:
            1day/1week 12h · 4h 30m · 1h 10m · 15min 4m · /price 60s
  • LIMIT   at most TD_RATE_PER_MIN real requests per rolling minute (default 7,
            one under the cap); callers queue for a slot. If the wait would exceed
            TD_MAX_WAIT_S (default 75) the request fails fast with a local 429.
  • BUDGET  counts requests per UTC day (TD_DAILY_LIMIT, default 790) — over budget,
            only cached data is served.
"""

from __future__ import annotations

import asyncio
import collections
import contextvars
import json
import threading
import time
from typing import Dict, Optional, Tuple
from urllib.parse import parse_qsl, urlsplit

from decouple import config

RATE = int(config("TD_RATE_PER_MIN", default="7"))
MAX_WAIT_S = float(config("TD_MAX_WAIT_S", default="75"))
DAILY_LIMIT = int(config("TD_DAILY_LIMIT", default="790"))
HOST = "api.twelvedata.com"
TTL = {"1week": 43200, "1month": 43200, "1day": 43200, "4h": 1800, "2h": 1200,
       "1h": 600, "30min": 300, "15min": 240, "5min": 120, "1min": 50}

# per-call override of the queue wait (the price pool asks for a short wait first)
WAIT: "contextvars.ContextVar[Optional[float]]" = contextvars.ContextVar("td_wait", default=None)

_lock = threading.Lock()
_slots: collections.deque = collections.deque(maxlen=200)    # reserved start times
_cache: "collections.OrderedDict[str, Tuple[float, bytes]]" = collections.OrderedDict()
_stats = {"day": "", "requests": 0, "cache_hits": 0, "rejected": 0}
# TwelveData's DAILY credits are counted on their side across our restarts; ours used to reset to 0
# on every deploy (several deploys a day → 815/800 used). The count is now saved, and a "run out of
# API credits for the day" reply stops every call until the next UTC midnight.
_persist = {"loaded": False, "saved_n": 0, "exhausted_until": 0.0}
_installed = {"done": False}


def _day() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def cache_key(url: str) -> Tuple[str, int]:
    """(key without the apikey, ttl seconds) for a TwelveData URL."""
    parts = urlsplit(url)
    q = sorted((k, v) for k, v in parse_qsl(parts.query) if k != "apikey")
    ttl = 60 if parts.path.endswith("/price") else TTL.get(dict(q).get("interval", ""), 300)
    return parts.path + "?" + "&".join(f"{k}={v}" for k, v in q), ttl


def cache_get(key: str, ttl: int) -> Optional[bytes]:
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            _cache.move_to_end(key)
            _stats["cache_hits"] += 1
            return hit[1]
    return None


def cache_put(key: str, body: bytes) -> None:
    with _lock:
        _cache[key] = (time.time(), body)
        _cache.move_to_end(key)
        while len(_cache) > 600:
            _cache.popitem(last=False)


def reserve(max_wait: float = MAX_WAIT_S, now: Optional[float] = None,
            credits: int = 1) -> Optional[float]:
    """Reserve ``credits`` slots (TwelveData bills 1 credit PER SYMBOL in a batch
    request). Returns seconds to wait before sending, or None (queue/budget full)."""
    credits = max(1, int(credits))
    with _lock:
        now = time.time() if now is None else now
        if _stats["day"] != _day():
            _stats.update(day=_day(), requests=0, rejected=0, cache_hits=0)
        if now < _persist["exhausted_until"]:
            _stats["rejected"] += 1
            return None
        if _stats["requests"] + credits > DAILY_LIMIT:
            _stats["rejected"] += 1
            return None
        # All credits of ONE request are spent at the SAME moment T (TwelveData bills a batch of
        # 7 symbols as 7 credits when the request lands). Pick the earliest T ≥ now such that no
        # 60.5 s window around T holds more than RATE credits — the old code spread a batch's
        # slots over time, so a later call could land in the same clock minute (9 > 8 credits).
        while _slots and _slots[0] < now - 61:
            _slots.popleft()
        start = None
        for t in sorted({now} | {x + 60.5 for x in _slots if x + 60.5 >= now}):
            if t - now > max_wait:
                break
            busy = sum(1 for x in _slots if t - 60.5 < x < t + 60.5)
            if busy + credits <= RATE or busy == 0:
                start = t
                break
        if start is None:
            _stats["rejected"] += 1
            return None
        for _ in range(credits):
            _slots.append(start)
        _slots_sorted = sorted(_slots)                 # keep the deque in time order for pruning
        _slots.clear()
        _slots.extend(_slots_sorted)
        _stats["requests"] += credits
        return start - now


def next_utc_midnight(now: Optional[float] = None) -> float:
    now = time.time() if now is None else now
    return (int(now // 86400) + 1) * 86400.0


def out_of_daily_credits(body: bytes) -> bool:
    try:
        d = json.loads(body)
    except ValueError:
        return False
    return isinstance(d, dict) and str(d.get("code")) == "429" and "for the day" in str(d.get("message", ""))


async def _sync_daily() -> None:
    """Load today's count once after boot (never lower than what we have) and save it every
    10 requests, so a redeploy does not hand us a fresh 790."""
    try:
        from services import data_store
        if not _persist["loaded"]:
            v, _ = await data_store.get("td_daily")
            v = dict(v or {})
            with _lock:
                if v.get("day") == _day():
                    _stats["day"] = _day()
                    _stats["requests"] = max(_stats["requests"], int(v.get("requests") or 0))
                    _persist["exhausted_until"] = max(_persist["exhausted_until"],
                                                      float(v.get("exhausted_until") or 0))
                _persist["saved_n"] = _stats["requests"]
            _persist["loaded"] = True
        if _stats["requests"] - _persist["saved_n"] >= 10 or _persist.get("dirty"):
            await data_store.put("td_daily", {"day": _stats["day"] or _day(), "requests": _stats["requests"],
                                              "exhausted_until": _persist["exhausted_until"]})
            _persist["saved_n"], _persist["dirty"] = _stats["requests"], False
    except Exception:
        pass


def credits_for(url: str) -> int:
    sym = dict(parse_qsl(urlsplit(url).query)).get("symbol", "")
    return max(1, len([x for x in sym.split(",") if x.strip()]))


async def acquire(max_wait: float = MAX_WAIT_S, credits: int = 1) -> bool:
    w = reserve(max_wait, credits=credits)
    if w is None:
        return False
    if w > 0:
        await asyncio.sleep(w)
    return True


def acquire_sync(max_wait: float = MAX_WAIT_S, credits: int = 1) -> bool:
    w = reserve(max_wait, credits=credits)
    if w is None:
        return False
    if w > 0:
        time.sleep(w)
    return True


def _ok_payload(body: bytes) -> bool:
    try:
        d = json.loads(body)
    except ValueError:
        return False
    return isinstance(d, dict) and d.get("status") != "error" and ("values" in d or "price" in d)


def record_fresh(url: str, body: bytes) -> None:
    """Tell the freshness guard which symbols just returned REAL (non-cached) data —
    every TwelveData path (series, /price, batches) passes here, not only ohlc_service.
    For a batch, only symbols whose own entry is valid count."""
    try:
        from services.freshness import record
        syms = [x.strip() for x in dict(parse_qsl(urlsplit(url).query)).get("symbol", "").split(",")
                if x.strip()]
        d = json.loads(body)
        for sym in syms:
            node = d.get(sym) if len(syms) > 1 else d
            if isinstance(node, dict) and node.get("status") != "error" and \
                    ("price" in node or "values" in node):
                record(sym, "twelvedata")
    except Exception:
        pass


def install() -> None:
    """Wrap httpx.AsyncClient.send once (idempotent)."""
    if _installed["done"]:
        return
    import httpx
    orig = httpx.AsyncClient.send

    async def send(self, request, *args, **kwargs):
        if request.url.host != HOST:
            return await orig(self, request, *args, **kwargs)
        key, ttl = cache_key(str(request.url))
        body = cache_get(key, ttl)
        if body is not None:
            return httpx.Response(200, content=body, request=request,
                                  headers={"content-type": "application/json", "x-td-cache": "hit"})
        w = WAIT.get()
        await _sync_daily()
        if not await acquire(max_wait=MAX_WAIT_S if w is None else w, credits=credits_for(str(request.url))):
            msg = {"status": "error", "code": 429,
                   "message": "local TwelveData limiter: queue/budget full — try later"}
            return httpx.Response(200, json=msg, request=request)
        resp = await orig(self, request, *args, **kwargs)
        raw = await resp.aread()
        if out_of_daily_credits(raw):                 # their day is spent: stop until 00:00 UTC
            with _lock:
                _persist["exhausted_until"] = next_utc_midnight()
                _persist["dirty"] = True
            await _sync_daily()
        if resp.status_code == 200 and _ok_payload(raw):
            cache_put(key, raw)
            record_fresh(str(request.url), raw)
        return resp

    httpx.AsyncClient.send = send
    _installed["done"] = True


def status() -> Dict:
    with _lock:
        now = time.time()
        recent = sum(1 for t in _slots if now - 60 <= t <= now)
        return {"installed": _installed["done"], "rate_per_min": RATE, "daily_limit": DAILY_LIMIT,
                "exhausted_until_utc": (time.strftime("%Y-%m-%d %H:%M", time.gmtime(_persist["exhausted_until"]))
                                        if _persist["exhausted_until"] > now else None),
                "used_today": _stats["requests"], "cache_hits_today": _stats["cache_hits"],
                "rejected_today": _stats["rejected"], "in_last_minute": recent,
                "cached_series": len(_cache)}
