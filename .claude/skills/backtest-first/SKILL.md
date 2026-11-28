---
name: backtest-first
description: Test any new trading idea honestly BEFORE building it — point-in-time data, costs, filters, variant count and a luck correction, one results table. Use whenever the owner proposes a rule, entry, exit, filter or engine ("what if we…", "can this be good…").
---
# Backtest first (unlocked at M0)

How the owner's ATR-breakout idea became the gold weekly engine (and how a losing version was not
shipped). Skills to lean on: lookahead-bias, transaction-costs, backtest-overfitting,
deflated-sharpe, walk-forward-cv.

## Data (scratchpad, never the repo)
- Crypto + gold proxy: `https://data-api.binance.vision/api/v3/klines` (BTCUSDT, PAXGUSDT; 1000
  bars per call, page with endTime). Kraken OHLC for daily BTC.
- Use New York time for sessions / day opens (`zoneinfo America/New_York`).

## Rules
1. **Point-in-time**: every value at bar t uses bars ≤ t only (ATR from completed days, trend from
   completed closes, profiles classified with bars up to the decision time).
2. **Costs**: ≥ 0.04 % round trip (more for thin markets).
3. **Run the owner's exact rules first**, then variants with the system's filters: daily trend
   (close > SMA20 > SMA60), OU state, vol regime, range-map exhaustion.
4. **Count every variant tried.** Report it. A t ≈ 2 after 30 variants is "promising, not proven".
5. One table per market: n, win %, avg %/trade, total, PF, t, max DD.
6. Explain WHY a version fails (e.g. "TPs cut the few trend days that pay for everything").

## Verdict
- No edge → say so, show the best filtered version, suggest what to test next.
- Edge → build it **paper-tracked** first (cards + ledger), replay history through the live engine
  to confirm it reproduces the backtest, warm-up silently on first run, promote to the EA only at
  the roadmap milestone (≈ 30 live paper trades).
