"""Signal lab — AI-discovered alpha signals on our own markets.

Adapted from NVIDIA's Quantitative Signal Discovery Agent (Apache-2.0) idea: an LLM
proposes signal formulas, they are evaluated by rank IC (Spearman correlation of the
signal with the NEXT day's return across markets), and weak ones are sent back with
advice for another round. Differences, for safety and for our universe:

  • formulas are a small whitelisted expression language parsed with ``ast`` —
    LLM text is NEVER executed as Python;
  • universe = the EA's 15 markets (daily bars: broker feed first, then the free pool);
  • a signal must hold up OUT OF SAMPLE (last 30 % of days) to be accepted;
  • accepted signals give each market a BUY / SELL tilt; the council's SPOTTER agent
    (the sniper's look-out) votes FOR / AGAINST a card from it — graded and muted like
    every other agent if it proves unreliable.

Grammar (x, y = expressions, n = integer window 2..120):
  fields     open high low close ret (= close / delay(close,1) - 1) range (= high - low)
  arithmetic + - * / unary -  numbers
  time       delay(x,n) delta(x,n) ts_return(x,n) ts_mean ts_std ts_sum ts_min ts_max
             ts_rank ts_zscore ema (x,n)   ts_corr(x,y,n)
  cross      rank(x) demean(x)     elementwise  abs sign log sqrt max(x,y) min(x,y)
"""

from __future__ import annotations

import ast
import json
import math
import re
import time
from typing import Dict, List, Optional, Tuple

from decouple import config

UNIVERSE = [s.strip() for s in str(config(
    "SIGNAL_LAB_UNIVERSE", default="BTCUSD,XAUUSD,XAGUSD,USOIL,US30,US100,US500,GER40,EURUSD,GBPUSD,"
                                   "USDJPY,USDCHF,EURJPY,GBPJPY,AUDUSD")).split(",") if s.strip()]
DAYS = int(config("SIGNAL_LAB_DAYS", default="500"))
MIN_IC = float(config("SIGNAL_LAB_MIN_IC", default="0.03"))
MIN_T = float(config("SIGNAL_LAB_MIN_T", default="2.0"))
# A daily cross-market rank IC above ~0.15 is not a real edge — it is a data artifact (bars from
# different sources closing at different times, stale closes). Such signals are rejected.
MAX_IC = float(config("SIGNAL_LAB_MAX_IC", default="0.15"))
METHOD = "open2open-dsr-v1"        # scoring method; signals scored any other way are re-earned
DSR_MIN = float(config("SIGNAL_LAB_DSR_MIN", default="0.95"))   # deflated-Sharpe probability floor
TRIALS_KEY = "signal_lab_trials"   # every formula ever scored counts (ml4t deflated-sharpe skill)
SPOT_TILT = float(config("SPOTTER_MIN_TILT", default="0.34"))   # |tilt| needed for the Spotter to vote
KEY = "signal_lab"
MAX_SIGNALS = 30
OOS_SHARE = 0.3
MIN_CROSS = 8                       # markets needed on a day for a cross-sectional IC

Panel = List[List[Optional[float]]]  # [day][market]


# ── data ──────────────────────────────────────────────────────────────────────────
async def _daily(symbol: str, n: int) -> List[Dict]:
    """Oldest-first daily bars {d, open, high, low, close}."""
    d = None
    try:
        from services import broker_feed
        d = await broker_feed.td_values(symbol, "1day", n, "UTC")
    except Exception:
        d = None
    if not d or len(d.get("values") or []) < 60:
        try:
            from services.price_pool import alt_values
            d = await alt_values(symbol, "1day", n)
        except Exception:
            d = None
    out = []
    for v in (d or {}).get("values") or []:
        try:
            vol = float(v.get("volume") or 0)
            out.append({"d": str(v["datetime"])[:10], "open": float(v["open"]), "high": float(v["high"]),
                        "low": float(v["low"]), "close": float(v["close"]), "volume": vol if vol > 0 else None})
        except (KeyError, TypeError, ValueError):
            continue
    return sorted({b["d"]: b for b in out}.values(), key=lambda b: b["d"])


def build_panel(bars: Dict[str, List[Dict]]) -> Tuple[List[str], List[str], Dict[str, Panel]]:
    """Align markets on the union of dates (missing → None)."""
    syms = [s for s in bars if len(bars[s]) >= 60]
    dates = sorted({b["d"] for s in syms for b in bars[s]})
    idx = {d: i for i, d in enumerate(dates)}
    fields = {f: [[None] * len(syms) for _ in dates] for f in ("open", "high", "low", "close", "volume")}
    for j, s in enumerate(syms):
        for b in bars[s]:
            for f in fields:
                fields[f][idx[b["d"]]][j] = b.get(f)            # volume None where the feed has none (FX)
    return dates, syms, fields


_panel_cache: Dict = {"t": 0.0, "v": None}


async def panel(force: bool = False):
    if not force and _panel_cache["v"] and time.time() - _panel_cache["t"] < 6 * 3600:
        return _panel_cache["v"]
    import asyncio
    got = await asyncio.gather(*(_daily(s, DAYS) for s in UNIVERSE), return_exceptions=True)
    bars = {s: g for s, g in zip(UNIVERSE, got) if isinstance(g, list)}
    v = build_panel(bars)
    _panel_cache.update(t=time.time(), v=v)
    return v


# ── formula language ──────────────────────────────────────────────────────────────
class FormulaError(ValueError):
    pass


def _cols(x: Panel) -> int:
    return len(x[0]) if x else 0


def _map(x: Panel, f) -> Panel:
    return [[(None if v is None else _safe(f, v)) for v in row] for row in x]


def _safe(f, *a):
    try:
        r = f(*a)
        return r if r is not None and math.isfinite(r) else None
    except (ValueError, ZeroDivisionError, OverflowError, TypeError):
        return None


def _zip(x: Panel, y: Panel, f) -> Panel:
    return [[(None if a is None or b is None else _safe(f, a, b)) for a, b in zip(rx, ry)] for rx, ry in zip(x, y)]


def _const(c: float, like: Panel) -> Panel:
    return [[c] * _cols(like) for _ in like]


def _ts(x: Panel, n: int, f) -> Panel:
    """Rolling window of the last n values per market (all present) → f(window)."""
    T, J = len(x), _cols(x)
    out: Panel = [[None] * J for _ in range(T)]
    for j in range(J):
        col = [row[j] for row in x]
        for t in range(n - 1, T):
            w = col[t - n + 1:t + 1]
            if None not in w:
                out[t][j] = _safe(f, w)
    return out


def _mean(w):
    return sum(w) / len(w)


def _std(w):
    m = _mean(w)
    return math.sqrt(sum((v - m) ** 2 for v in w) / (len(w) - 1)) if len(w) > 1 else None


def _rank_last(w):
    last = w[-1]
    return sum(1 for v in w if v <= last) / len(w)


def _z(w):
    s = _std(w)
    return (w[-1] - _mean(w)) / s if s else None


def _ema(x: Panel, n: int) -> Panel:
    a = 2 / (n + 1)
    out: Panel = [[None] * _cols(x) for _ in x]
    for j in range(_cols(x)):
        prev = None
        for t, row in enumerate(x):
            v = row[j]
            if v is None:
                prev = None
                continue
            prev = v if prev is None else a * v + (1 - a) * prev
            out[t][j] = prev
    return out


def _shift(x: Panel, n: int) -> Panel:
    J = _cols(x)
    return [[None] * J for _ in range(min(n, len(x)))] + x[:max(0, len(x) - n)]


def _corr(a: List[float], b: List[float]) -> Optional[float]:
    if len(a) < 3:
        return None
    ma, mb = _mean(a), _mean(b)
    va = sum((v - ma) ** 2 for v in a)
    vb = sum((v - mb) ** 2 for v in b)
    if va <= 0 or vb <= 0:
        return None
    return sum((p - ma) * (q - mb) for p, q in zip(a, b)) / math.sqrt(va * vb)


def _ts_corr(x: Panel, y: Panel, n: int) -> Panel:
    T, J = len(x), _cols(x)
    out: Panel = [[None] * J for _ in range(T)]
    for j in range(J):
        cx, cy = [r[j] for r in x], [r[j] for r in y]
        for t in range(n - 1, T):
            wx, wy = cx[t - n + 1:t + 1], cy[t - n + 1:t + 1]
            if None not in wx and None not in wy:
                out[t][j] = _corr(wx, wy)
    return out


def _ranks(vals: List[float]) -> List[float]:
    """Average ranks (ties share), scaled 0..1."""
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    r = [0.0] * len(vals)
    i = 0
    while i < len(order):
        k = i
        while k + 1 < len(order) and vals[order[k + 1]] == vals[order[i]]:
            k += 1
        avg = (i + k) / 2
        for m in range(i, k + 1):
            r[order[m]] = avg
        i = k + 1
    d = max(1, len(vals) - 1)
    return [v / d for v in r]


def _cs(x: Panel, f) -> Panel:
    out = []
    for row in x:
        idx = [j for j, v in enumerate(row) if v is not None]
        new = [None] * len(row)
        if idx:
            res = f([row[j] for j in idx])
            for j, v in zip(idx, res):
                new[j] = v
        out.append(new)
    return out


_TS1 = {"ts_mean": _mean, "ts_std": _std, "ts_sum": sum, "ts_min": min, "ts_max": max,
        "ts_rank": _rank_last, "ts_zscore": _z}
_UNARY = {"abs": abs, "sign": lambda v: (v > 0) - (v < 0), "log": lambda v: math.log(v) if v > 0 else None,
          "sqrt": lambda v: math.sqrt(v) if v >= 0 else None}
FUNCS = set(_TS1) | set(_UNARY) | {"delay", "delta", "ts_return", "ema", "ts_corr", "rank", "demean", "max", "min",
                                   "decay_linear", "ts_argmax", "ts_argmin", "spow", "ts_cov", "scale"}
FIELDS = ("open", "high", "low", "close", "ret", "returns", "range", "volume", "vwap", "adv20")
MAX_NODES = 90


def _decay(w):
    """Linearly decaying weights, newest heaviest (WorldQuant decay_linear)."""
    n = len(w)
    tot = n * (n + 1) / 2
    return sum(v * (i + 1) for i, v in enumerate(w)) / tot


def _argmax(w):
    return max(range(len(w)), key=lambda i: w[i]) / (len(w) - 1 or 1)


def _argmin(w):
    return min(range(len(w)), key=lambda i: w[i]) / (len(w) - 1 or 1)


def _ts_cov(x: Panel, y: Panel, n: int) -> Panel:
    T, J = len(x), _cols(x)
    out: Panel = [[None] * J for _ in range(T)]
    for j in range(J):
        cx, cy = [r[j] for r in x], [r[j] for r in y]
        for t in range(n - 1, T):
            wx, wy = cx[t - n + 1:t + 1], cy[t - n + 1:t + 1]
            if None not in wx and None not in wy:
                mx, my = _mean(wx), _mean(wy)
                out[t][j] = sum((a - mx) * (b - my) for a, b in zip(wx, wy)) / (n - 1)
    return out


def _window(node) -> int:
    if not (isinstance(node, ast.Constant) and isinstance(node.value, (int, float))):
        raise FormulaError("window must be a number")
    n = int(node.value)
    if not 1 <= n <= 120:
        raise FormulaError("window must be 1..120")
    return n


def evaluate(formula: str, fields: Dict[str, Panel]) -> Panel:
    """Parse ``formula`` with the whitelisted grammar and compute it on the panel."""
    formula = str(formula or "").strip()
    if not formula or len(formula) > 400:
        raise FormulaError("empty or too long")
    try:
        tree = ast.parse(formula, mode="eval")
    except SyntaxError as e:
        raise FormulaError(f"syntax: {e.msg}")
    if sum(1 for _ in ast.walk(tree)) > MAX_NODES:
        raise FormulaError("formula too complex")
    close = fields["close"]
    env = dict(fields)
    env["ret"] = _zip(close, _shift(close, 1), lambda a, b: a / b - 1)
    env["returns"] = env["ret"]
    env["range"] = _zip(fields["high"], fields["low"], lambda a, b: a - b)
    vol = fields.get("volume") or [[None] * _cols(close) for _ in close]
    env["volume"] = vol
    # daily VWAP is not in daily bars: the typical price (H+L+C)/3 stands in (as in most public ports)
    env["vwap"] = _zip(_zip(fields["high"], fields["low"], lambda a, b: a + b), close, lambda s, c: (s + c) / 3)
    env["adv20"] = _ts(vol, 20, _mean)

    def ev(n) -> Panel:
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return _const(float(n.value), close)
        if isinstance(n, ast.Name):
            if n.id not in FIELDS:
                raise FormulaError(f"unknown field '{n.id}'")
            return env[n.id]
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v = ev(n.operand)
            return _map(v, lambda a: -a) if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            a, b = ev(n.left), ev(n.right)
            f = {ast.Add: lambda p, q: p + q, ast.Sub: lambda p, q: p - q, ast.Mult: lambda p, q: p * q,
                 ast.Div: lambda p, q: p / q if q else None}[type(n.op)]
            return _zip(a, b, f)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and not n.keywords:
            name, args = n.func.id, n.args
            if name not in FUNCS:
                raise FormulaError(f"unknown function '{name}'")
            if name in _TS1:
                _arity(name, args, 2)
                f = _TS1[name]
                return _ts(ev(args[0]), max(2, _window(args[1])), f)
            if name in _UNARY:
                _arity(name, args, 1)
                return _map(ev(args[0]), _UNARY[name])
            if name == "delay":
                _arity(name, args, 2)
                return _shift(ev(args[0]), _window(args[1]))
            if name == "delta":
                _arity(name, args, 2)
                x = ev(args[0])
                return _zip(x, _shift(x, _window(args[1])), lambda p, q: p - q)
            if name == "ts_return":
                _arity(name, args, 2)
                x = ev(args[0])
                return _zip(x, _shift(x, _window(args[1])), lambda p, q: p / q - 1 if q else None)
            if name == "ema":
                _arity(name, args, 2)
                return _ema(ev(args[0]), max(2, _window(args[1])))
            if name == "ts_corr":
                _arity(name, args, 3)
                return _ts_corr(ev(args[0]), ev(args[1]), max(3, _window(args[2])))
            if name == "rank":
                _arity(name, args, 1)
                return _cs(ev(args[0]), _ranks)
            if name == "demean":
                _arity(name, args, 1)
                return _cs(ev(args[0]), lambda v: [a - _mean(v) for a in v])
            if name in ("max", "min"):
                _arity(name, args, 2)
                return _zip(ev(args[0]), ev(args[1]), max if name == "max" else min)
            if name in ("decay_linear", "ts_argmax", "ts_argmin"):
                _arity(name, args, 2)
                f = {"decay_linear": _decay, "ts_argmax": _argmax, "ts_argmin": _argmin}[name]
                return _ts(ev(args[0]), max(2, _window(args[1])), f)
            if name == "spow":                            # signed power, exponent must be a number
                _arity(name, args, 2)
                if not (isinstance(args[1], ast.Constant) and isinstance(args[1].value, (int, float))):
                    raise FormulaError("spow exponent must be a number")
                e = float(args[1].value)
                if not 0 < e <= 5:
                    raise FormulaError("spow exponent must be 0..5")
                return _map(ev(args[0]), lambda v: math.copysign(abs(v) ** e, v))
            if name == "ts_cov":
                _arity(name, args, 3)
                return _ts_cov(ev(args[0]), ev(args[1]), max(3, _window(args[2])))
            if name == "scale":                           # cross-sectional: x / Σ|x|
                _arity(name, args, 1)
                return _cs(ev(args[0]), lambda v: [a / (sum(abs(b) for b in v) or 1) for a in v])
        raise FormulaError(f"not allowed: {type(n).__name__}")

    return ev(tree)


def _arity(name: str, args, k: int) -> None:
    if len(args) != k:
        raise FormulaError(f"{name} takes {k} argument(s)")


# ── scoring ───────────────────────────────────────────────────────────────────────
def forward_returns(close: Panel, h: int = 1) -> Panel:
    return _zip(_shift_back(close, h), close, lambda a, b: a / b - 1 if b else None)


def forward_open_returns(opn: Panel, h: int = 1) -> Panel:
    """Return from the NEXT day's open to the open h days later — what a trade placed after
    today's close actually earns. Close-to-close returns leak when a source's daily "close" is
    a snapshot taken before the bar's high/low finished (free FX feeds): the move after the
    snapshot is then in both the signal and the 'future' return (close-location IC 0.3)."""
    nxt = _shift_back(opn, 1)
    return _zip(_shift_back(opn, 1 + h), nxt, lambda a, b: a / b - 1 if b else None)


def _shift_back(x: Panel, n: int) -> Panel:
    J = _cols(x)
    return x[n:] + [[None] * J for _ in range(min(n, len(x)))]


def daily_ic(sig: Panel, fwd: Panel) -> List[Optional[float]]:
    out = []
    for rs, rf in zip(sig, fwd):
        pairs = [(a, b) for a, b in zip(rs, rf) if a is not None and b is not None]
        if len(pairs) < MIN_CROSS or len({a for a, _ in pairs}) < 3:
            out.append(None)
            continue
        out.append(_corr(_ranks([a for a, _ in pairs]), _ranks([b for _, b in pairs])))
    return out


def _stats(ics: List[float]) -> Dict:
    if len(ics) < 20:
        return {"ic": None, "t": None, "days": len(ics)}
    m, s = _mean(ics), _std(ics)
    return {"ic": round(m, 4), "t": round(m / (s / math.sqrt(len(ics))), 2) if s else None,
            "ir": round(m / s, 3) if s else None, "hit": round(sum(1 for v in ics if v * m > 0) / len(ics), 3),
            "days": len(ics)}


def score(formula: str, fields: Dict[str, Panel]) -> Dict:
    """In-sample / out-of-sample rank IC of a formula vs next-day return."""
    try:
        sig = evaluate(formula, fields)
    except FormulaError as e:
        return {"formula": formula, "error": str(e)}
    ics = daily_ic(sig, forward_open_returns(fields["open"]))
    valid = [(i, v) for i, v in enumerate(ics) if v is not None]
    if len(valid) < 60:
        return {"formula": formula, "error": f"too few scored days ({len(valid)})"}
    cut = int(len(valid) * (1 - OOS_SHARE))
    ins, oos = [v for _, v in valid[:cut]], [v for _, v in valid[cut:]]
    r = {"formula": formula, "in": _stats(ins), "oos": _stats(oos), "all": _stats([v for _, v in valid])}
    r["accepted"], r["direction"] = judge(r)
    return r


def judge(r: Dict) -> Tuple[bool, int]:
    """Strong in sample AND the same sign, at least half as strong, out of sample.
    A reliably NEGATIVE IC is accepted too, traded inverted (direction −1)."""
    ins, oos = r["in"], r["oos"]
    if ins.get("ic") is None or oos.get("ic") is None or ins.get("t") is None:
        return False, 0
    d = 1 if ins["ic"] > 0 else -1
    if max(abs(ins["ic"]), abs(oos["ic"])) > MAX_IC:
        r["suspect"] = f"IC above {MAX_IC} — too good to be real, likely a data artifact"
        return False, 0
    ok = abs(ins["ic"]) >= MIN_IC and abs(ins["t"]) >= MIN_T and oos["ic"] * d >= MIN_IC / 2
    return ok, d if ok else 0


# ── the LLM loop ──────────────────────────────────────────────────────────────────
SYSTEM = (
    "You are a quantitative researcher. Propose daily cross-market alpha signals for "
    f"{len(UNIVERSE)} markets (FX, metals, oil, indices, BTC). A signal is ONE formula in this exact "
    "language (anything else is rejected):\n"
    "fields: open high low close ret range   (no volume)\n"
    "operators: + - * / and unary minus, numbers\n"
    "time-series (n = integer 1..120): delay(x,n) delta(x,n) ts_return(x,n) ts_mean(x,n) ts_std(x,n) "
    "ts_sum(x,n) ts_min(x,n) ts_max(x,n) ts_rank(x,n) ts_zscore(x,n) ema(x,n) ts_corr(x,y,n)\n"
    "cross-section: rank(x) demean(x)   elementwise: abs sign log sqrt max(x,y) min(x,y)\n"
    "Prices differ wildly in scale between markets, so use scale-free forms (returns, ratios, "
    "z-scores, ranks), never raw price levels. Higher signal = expect higher next-day return.\n"
    'Reply with JSON only: [{"name": "...", "formula": "...", "idea": "one line"}]')


# Classic starters scored on every run, so the library grows even when the AI is down.
STARTERS = [
    {"name": "1-day reversal", "formula": "-ret", "idea": "fade yesterday's move"},
    {"name": "5-day reversal", "formula": "-ts_return(close, 5)", "idea": "fade the week"},
    {"name": "20-day momentum", "formula": "ts_return(close, 20)", "idea": "trend persistence"},
    {"name": "z-score fade", "formula": "-ts_zscore(close, 20)", "idea": "Bollinger-style mean reversion"},
    {"name": "range expansion", "formula": "ts_zscore(range / close, 20) * sign(ret)", "idea": "breakout days follow through"},
    {"name": "trend quality", "formula": "ts_return(close, 10) / ts_std(ret, 10)", "idea": "smooth trends continue"},
    {"name": "close location", "formula": "-(close - low) / (high - low)", "idea": "closes near the high fade"},
    {"name": "ema gap fade", "formula": "-(close / ema(close, 10) - 1)", "idea": "stretch from the 10 EMA snaps back"},
]


def parse_ideas(text: str) -> List[Dict]:
    text = re.sub(r"```(?:json)?", "", text or "")
    m = re.search(r"\[.*\]", text, re.S)
    data = None
    if m:
        try:
            data = json.loads(m.group(0))
        except ValueError:
            data = None
    if data is None:                                  # {"signals": [...]} or one object per line
        try:
            obj = json.loads(text[text.index("{"):text.rindex("}") + 1])
            data = next((v for v in obj.values() if isinstance(v, list)), [obj]) if isinstance(obj, dict) else None
        except ValueError:
            data = None
    if data is None:
        data = [{"name": "f", "formula": f} for f in re.findall(r'"formula"\s*:\s*"([^"]+)"', text)]
    out = []
    for d in data if isinstance(data, list) else []:
        if isinstance(d, dict) and isinstance(d.get("formula"), str):
            out.append({"name": str(d.get("name") or "signal")[:60], "formula": d["formula"][:400],
                        "idea": str(d.get("idea") or "")[:200]})
    return out


def _feedback(results: List[Dict]) -> str:
    lines = []
    for r in results:
        if r.get("error"):
            lines.append(f"- {r['formula']} → REJECTED: {r['error']}")
        elif r.get("suspect"):
            lines.append(f"- {r['formula']} → REJECTED: {r['suspect']}")
        elif r.get("deflated"):
            lines.append(f"- {r['formula']} → REJECTED: {r['deflated']}")
        else:
            lines.append(f"- {r['formula']} → in-sample IC {r['in']['ic']} (t {r['in']['t']}), "
                         f"out-of-sample IC {r['oos']['ic']}{' ✅ accepted' if r['accepted'] else ''}")
    return "\n".join(lines)


async def run(theme: str = "momentum and mean reversion", rounds: int = 3, per_round: int = 5,
              ask=None) -> Dict:
    """Generate → score → advise → retry. ``ask`` (tests) replaces the NVIDIA call."""
    if ask is None:
        from services import ai_sentiment as ai

        async def ask(msgs):                    # big reasoning models first, the fast chain as back-up
            return await ai.ask_model(msgs, role="deep") or await ai.ask_model(msgs, role="fast")
    dates, syms, fields = await panel()
    if len(syms) < MIN_CROSS or len(dates) < 120:
        return {"ok": False, "reason": f"not enough data ({len(syms)} markets, {len(dates)} days)"}
    msgs = [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"Theme: {theme}. Give {per_round} different signals."}]
    tried: List[Dict] = [score(i["formula"], fields) | {"name": i["name"], "idea": i["idea"], "starter": True}
                         for i in STARTERS]
    ai_note = None
    from services.alpha_library import LIBRARIES
    lib = LIBRARIES.get(theme.strip().lower().replace(" ", ""))
    if lib:                                               # published library: score it, no AI rounds
        tried += [score(i["formula"], fields) | {"name": i["name"], "idea": "published alpha", "library": True}
                  for i in lib]
        rounds = 0
    for rnd in range(max(0 if lib else 1, min(rounds, 5))):
        txt = await ask(msgs)
        if not txt:
            ai_note = "the AI gave no reply (check /lab ai)"
            break
        if not parse_ideas(txt):
            ai_note = f"the AI reply had no formulas: {txt[:120]!r}"
            msgs += [{"role": "assistant", "content": txt},
                     {"role": "user", "content": "Reply with the JSON array ONLY, no prose."}]
            continue
        batch = [score(i["formula"], fields) | {"name": i["name"], "idea": i["idea"]}
                 for i in parse_ideas(txt)[:per_round] if i["formula"] not in {t["formula"] for t in tried}]
        if not batch:
            break
        tried += batch
        msgs += [{"role": "assistant", "content": txt},
                 {"role": "user", "content": "Results (rank IC vs next-day return):\n" + _feedback(batch) +
                  f"\nKeep what works, fix errors, and give {per_round} NEW improved signals."}]
    total_trials = await count_trials(len(tried))
    apply_dsr(tried, total_trials)
    accepted = [t for t in tried if t.get("accepted")]
    before = {x["formula"] for x in await load()}
    saved = await save(accepted, theme, fields)
    library = await load()
    added = [x for x in library if x["formula"] not in before]
    _tilt_cache.update(t=0.0, v=None)
    return {"ok": True, "theme": theme, "markets": syms, "days": len(dates), "tried": len(tried),
            "ai_tried": sum(1 for t in tried if not t.get("starter") and not t.get("library")), "ai_note": ai_note,
            "library": len(lib) if lib else 0,
            "accepted": accepted, "saved_total": saved, "added": added,
            "suspect": sum(1 for t in tried if t.get("suspect")),
            "deflated": sum(1 for t in tried if t.get("deflated")), "trials_total": total_trials,
            "best": sorted([t for t in tried if not t.get("error") and not t.get("suspect")],
                           key=lambda t: -abs(t["all"].get("ic") or 0))[:5]}


async def load() -> List[Dict]:
    """Saved signals, minus any that fail today's sanity cap (older runs had none)."""
    from services import data_store
    v, _ = await data_store.get(KEY)
    return [s for s in (v or []) if s.get("method") == METHOD and max(abs((s.get("in") or {}).get("ic") or 0),
                                        abs((s.get("oos") or {}).get("ic") or 0)) <= MAX_IC]


async def save(new: List[Dict], theme: str, fields: Optional[Dict[str, Panel]] = None) -> int:
    if not new:
        return len(await load())
    from services import data_store
    cur = {s["formula"]: s for s in await load()}          # load() drops old-method signals
    for s in new:
        cur[s["formula"]] = {"formula": s["formula"], "name": s.get("name"), "idea": s.get("idea"),
                             "direction": s["direction"], "in": s["in"], "oos": s["oos"], "theme": theme,
                             "method": METHOD, "dsr": s.get("dsr"),
                             "t": round(time.time())}
    keep = sorted(cur.values(), key=lambda s: -abs(s["oos"].get("ic") or 0))
    if fields is not None:
        keep = dedupe(keep, fields)                           # one entry per signal family
    keep = keep[:MAX_SIGNALS]
    await data_store.put(KEY, keep)
    return len(keep)


# ── multiple-testing correction (Bailey & López de Prado deflated Sharpe) ─────────
def deflated_sharpe(observed: float, n_trials: int, sr_std: float, n_obs: int,
                    skew: float = 0.0, kurt: float = 3.0) -> float:
    """Probability that a per-period Sharpe (here: the daily IC information ratio) is real
    skill after picking the best of ``n_trials`` (ml4t deflated-sharpe skill)."""
    from statistics import NormalDist
    nd = NormalDist()
    n = max(2, n_trials)
    g = 0.5772156649
    e_max = sr_std * ((1 - g) * nd.inv_cdf(1 - 1 / n) + g * nd.inv_cdf(1 - 1 / (n * math.e)))
    var = (1 - skew * observed + (kurt - 1) / 4 * observed ** 2) / max(1, n_obs - 1)
    if var <= 0:
        return 0.0
    return nd.cdf((observed - e_max) / math.sqrt(var))


def apply_dsr(tried: List[Dict], n_trials: int) -> None:
    """Deflate every passing signal's in-sample IR against ALL formulas ever tried; a pass
    must also reach DSR ≥ DSR_MIN. Writes t['dsr']; demotes the ones that fail."""
    irs = [abs(t["in"]["ir"]) for t in tried if not t.get("error") and (t.get("in") or {}).get("ir") is not None]
    if len(irs) < 3:
        return
    sd = _std(irs) or 0.0
    for t in tried:
        ins = t.get("in") or {}
        if t.get("error") or ins.get("ir") is None:
            continue
        t["dsr"] = round(deflated_sharpe(abs(ins["ir"]), n_trials, sd, ins.get("days") or 0), 3)
        if t.get("accepted") and t["dsr"] < DSR_MIN:
            t["accepted"], t["direction"] = False, 0
            t["deflated"] = f"DSR {t['dsr']} < {DSR_MIN} after {n_trials} formulas tried — likely luck"


async def count_trials(new: int) -> int:
    """Running total of formulas scored, across every run (failures included)."""
    try:
        from services import data_store
        v, _ = await data_store.get(TRIALS_KEY)
        total = int(v or 0) + new
        await data_store.put(TRIALS_KEY, total)
        return total
    except Exception:
        return new


# ── de-duplication ────────────────────────────────────────────────────────────────
DUP_CORR = float(config("SIGNAL_LAB_DUP_CORR", default="0.8"))   # this alike = one idea


def _rank_rows(sig: Panel, days: int = 120) -> List[Optional[List[float]]]:
    """Signed cross-sectional ranks for the last ``days`` rows (None when too few markets)."""
    out = []
    for row in sig[-days:]:
        idx = [j for j, v in enumerate(row) if v is not None]
        if len(idx) < MIN_CROSS:
            out.append(None)
            continue
        rk = _ranks([row[j] for j in idx])
        full = [None] * len(row)
        for j, r in zip(idx, rk):
            full[j] = r
        out.append(full)
    return out


def similarity(a: List[Optional[List[float]]], b: List[Optional[List[float]]]) -> float:
    """Mean daily rank correlation of two signals (−1..1)."""
    cs = []
    for ra, rb in zip(a, b):
        if ra is None or rb is None:
            continue
        pairs = [(x, y) for x, y in zip(ra, rb) if x is not None and y is not None]
        if len(pairs) >= MIN_CROSS:
            c = _corr([x for x, _ in pairs], [y for _, y in pairs])
            if c is not None:
                cs.append(c)
    return _mean(cs) if cs else 0.0


def dedupe(signals: List[Dict], fields: Dict[str, Panel]) -> List[Dict]:
    """Keep the strongest of each family: -ret, -rank(ret) and -demean(ret) are ONE signal and
    must not get three votes. Signals are compared on their direction-adjusted daily ranks."""
    kept, kept_ranks = [], []
    for s in sorted(signals, key=lambda x: -abs((x.get("oos") or {}).get("ic") or 0)):
        try:
            rr = _rank_rows(evaluate(s["formula"], fields))
        except FormulaError:
            continue
        d = s.get("direction") or 1
        rr = [None if r is None else [None if v is None else d * v for v in r] for r in rr]
        if any(similarity(rr, k) > DUP_CORR for k in kept_ranks):
            continue
        kept.append(s)
        kept_ranks.append(rr)
    return kept


# ── votes ─────────────────────────────────────────────────────────────────────────
def tilt_from(signals: List[Dict], fields: Dict[str, Panel], syms: List[str]) -> Dict[str, Dict]:
    """Per market: mean over DISTINCT accepted signals of +1 (top third today) / −1 (bottom third)."""
    votes: Dict[str, List[int]] = {s: [] for s in syms}
    for s in dedupe(signals, fields):
        try:
            row = evaluate(s["formula"], fields)[-1]
        except FormulaError:
            continue
        idx = [j for j, v in enumerate(row) if v is not None]
        if len(idx) < MIN_CROSS:
            continue
        rk = _ranks([row[j] for j in idx])
        for j, r in zip(idx, rk):
            votes[syms[j]].append(s["direction"] * (1 if r >= 2 / 3 else -1 if r <= 1 / 3 else 0))
    return {sym: {"tilt": round(_mean(v), 2) if v else 0.0, "signals": len(v)} for sym, v in votes.items()}


_tilt_cache: Dict = {"t": 0.0, "v": None}


async def tilts(force: bool = False) -> Dict[str, Dict]:
    if not force and _tilt_cache["v"] is not None and time.time() - _tilt_cache["t"] < 3600:
        return _tilt_cache["v"]
    sigs = await load()
    v: Dict[str, Dict] = {}
    if sigs:
        try:                                              # drift watch: decayed signals sit out
            from services.drift import decayed_formulas
            off = await decayed_formulas()
            sigs = [s for s in sigs if s["formula"] not in off] or sigs[:0]
        except Exception:
            pass
        _, syms, fields = await panel()
        v = tilt_from(sigs, fields, syms) if sigs else {}
    _tilt_cache.update(t=time.time(), v=v)
    return v


def _key(symbol: str) -> str:
    return symbol.upper().replace("/", "").split(".")[0]


async def spotter(symbol: str) -> Optional[Dict]:
    """Today's tilt for ``symbol`` (None when the lab has no accepted signals)."""
    try:
        t = (await tilts()).get(_key(symbol))
    except Exception:
        return None
    return t if t and t.get("signals") else None
