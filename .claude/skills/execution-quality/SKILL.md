---
name: execution-quality
description: Measure what live execution costs — spread at entry, slippage vs the intended price, stop-loss slippage, rejected orders, fill delays — from the EA journal and setup log, per symbol and session. Use when live results lag the backtest, or before scaling size.
---
# Execution quality (unlocks at M2)

Gate: `services.milestones` (M2). Locked → explain what will be measured once trades exist.

## Measure (per symbol × session)
- Intended entry (setup log `entry`) vs fill (journal open price) → entry slippage in pips and R.
- Stop hits: planned stop vs close price on losing trades → stop slippage.
- Spread at entry (EA log) vs the symbol's typical spread; trades blocked by the spread filter.
- Rejected / retried orders (EA Experts log lines).
Skills: cost-model, slippage-modeling, transaction-costs, market-microstructure-traditional.

## Verdict
Cost per trade in R and % of the edge it eats. If costs eat > 30 % of the backtest edge on a
symbol/session → propose: different session, wider spread filter, limit entries, or drop the symbol.
