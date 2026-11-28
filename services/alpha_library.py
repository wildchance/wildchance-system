"""Published alpha formulas for the signal lab (translated into the lab's whitelisted grammar).

WorldQuant "101 Formulaic Alphas" (Kakushadze, 2016, arXiv:1601.00991) — the compatible ones,
re-written from the paper's published maths (no third-party code copied). Formulas with
conditionals, industry neutralisation or raw price LEVELS compared across markets are left out
or "adapted" (levels → ratios, e.g. open − vwap → open / vwap − 1), because gold, BTC and EURUSD
prices are not comparable. Daily VWAP is not in daily bars, so (H+L+C)/3 stands in.

Qlib Alpha158 (Microsoft Research Asia, MIT licence) — the K-bar shape features and the rolling
families ROC, MA, STD, MAX, MIN, RSV, RANK, IMAX, IMIN, IMXD, CORR, SUMP, CNTD, VMA, VSTD over
5 / 10 / 20 / 30 / 60 days (BETA / RSQR / RESI / quantile families left out).

Every formula still has to pass the lab's tests (out-of-sample, artefact cap, deflated Sharpe
against every formula ever tried, one vote per idea). They were designed for thousands of
stocks; on 15 macro markets most will fail — that is the point of testing them.
"""

from __future__ import annotations

from typing import Dict, List

WQ101: List[Dict] = [
    {"name": "WQ#2", "formula": "-1 * ts_corr(rank(delta(log(volume), 2)), rank((close - open) / open), 6)"},
    {"name": "WQ#3", "formula": "-1 * ts_corr(rank(open), rank(volume), 10)"},
    {"name": "WQ#4", "formula": "-1 * ts_rank(rank(low), 9)"},
    {"name": "WQ#5 (adapted)", "formula": "rank(open / (ts_sum(vwap, 10) / 10) - 1) * (-1 * abs(rank(close / vwap - 1)))"},
    {"name": "WQ#6", "formula": "-1 * ts_corr(open, volume, 10)"},
    {"name": "WQ#8 (adapted)", "formula": "-1 * rank(delta(ts_sum(returns, 5), 10))"},
    {"name": "WQ#12 (adapted)", "formula": "-1 * sign(delta(volume, 1)) * returns"},
    {"name": "WQ#13", "formula": "-1 * rank(ts_cov(rank(close), rank(volume), 5))"},
    {"name": "WQ#14", "formula": "(-1 * rank(delta(returns, 3))) * ts_corr(open, volume, 10)"},
    {"name": "WQ#15", "formula": "-1 * ts_sum(rank(ts_corr(rank(high), rank(volume), 3)), 3)"},
    {"name": "WQ#16", "formula": "-1 * rank(ts_cov(rank(high), rank(volume), 5))"},
    {"name": "WQ#18 (adapted)", "formula": "-1 * rank(ts_std(abs(close / open - 1), 5) + (close / open - 1) + ts_corr(close, open, 10))"},
    {"name": "WQ#20 (adapted)", "formula": "(-1 * rank(open / delay(high, 1) - 1)) * rank(open / delay(close, 1) - 1) * rank(open / delay(low, 1) - 1)"},
    {"name": "WQ#22 (adapted)", "formula": "-1 * (delta(ts_corr(high, volume, 5), 5) * rank(ts_std(returns, 20)))"},
    {"name": "WQ#26", "formula": "-1 * ts_max(ts_corr(ts_rank(volume, 5), ts_rank(high, 5), 5), 3)"},
    {"name": "WQ#28 (adapted)", "formula": "scale(ts_corr(adv20, low, 5) + ((high + low) / 2) / close - 1)"},
    {"name": "WQ#33", "formula": "rank(-1 * (1 - open / close))"},
    {"name": "WQ#34 (adapted)", "formula": "rank((1 - rank(ts_std(returns, 2) / ts_std(returns, 5))) + (1 - rank(returns)))"},
    {"name": "WQ#38", "formula": "(-1 * rank(ts_rank(close, 10))) * rank(close / open)"},
    {"name": "WQ#40 (adapted)", "formula": "(-1 * rank(ts_std(returns, 10))) * ts_corr(high, volume, 10)"},
    {"name": "WQ#41 (adapted)", "formula": "spow(high * low, 0.5) / vwap - 1"},
    {"name": "WQ#42 (adapted)", "formula": "rank(vwap / close - 1)"},
    {"name": "WQ#44", "formula": "-1 * ts_corr(high, rank(volume), 5)"},
    {"name": "WQ#53", "formula": "-1 * delta(((close - low) - (high - close)) / (close - low), 9)"},
    {"name": "WQ#54", "formula": "(-1 * (low - close) * spow(open, 5)) / ((low - high) * spow(close, 5))"},
    {"name": "WQ#55", "formula": "-1 * ts_corr(rank((close - ts_min(low, 12)) / (ts_max(high, 12) - ts_min(low, 12))), rank(volume), 6)"},
    {"name": "WQ#101 (adapted)", "formula": "(close - open) / (high - low)"},
]

_KBAR = [
    ("KMID", "(close - open) / open"), ("KLEN", "(high - low) / open"), ("KMID2", "(close - open) / (high - low)"),
    ("KUP", "(high - max(open, close)) / open"), ("KUP2", "(high - max(open, close)) / (high - low)"),
    ("KLOW", "(min(open, close) - low) / open"), ("KLOW2", "(min(open, close) - low) / (high - low)"),
    ("KSFT", "(2 * close - high - low) / open"), ("KSFT2", "(2 * close - high - low) / (high - low)"),
]
_ROLL = [
    ("ROC", "delay(close, {w}) / close"), ("MA", "ts_mean(close, {w}) / close"), ("STD", "ts_std(close, {w}) / close"),
    ("MAX", "ts_max(high, {w}) / close"), ("MIN", "ts_min(low, {w}) / close"),
    ("RSV", "(close - ts_min(low, {w})) / (ts_max(high, {w}) - ts_min(low, {w}))"),
    ("RANK", "ts_rank(close, {w})"), ("IMAX", "ts_argmax(high, {w})"), ("IMIN", "ts_argmin(low, {w})"),
    ("IMXD", "ts_argmax(high, {w}) - ts_argmin(low, {w})"), ("CORR", "ts_corr(close, log(volume + 1), {w})"),
    ("SUMP", "ts_sum(max(delta(close, 1), 0), {w}) / ts_sum(abs(delta(close, 1)), {w})"),
    ("CNTD", "ts_mean(sign(delta(close, 1)), {w})"), ("VMA", "ts_mean(volume, {w}) / volume"),
    ("VSTD", "ts_std(volume, {w}) / volume"),
]
ALPHA158: List[Dict] = [{"name": f"Qlib {n}", "formula": f} for n, f in _KBAR] + \
    [{"name": f"Qlib {n}{w}", "formula": f.format(w=w)} for n, f in _ROLL for w in (5, 10, 20, 30, 60)]

LIBRARIES = {"alpha101": WQ101, "alpha158": ALPHA158, "alphas": WQ101 + ALPHA158}
