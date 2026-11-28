---
name: weekly-review
description: Weekend review of what worked — /stats, /labels, /drift, range maps, paper engines — ending in keep / mute / loosen / test-next decisions. Use when the owner sends /stats or /labels output, asks "how did we do this week", or at the weekend.
---
# Weekly review (unlocks at M1 — 20 EA trades + 50 labelled setups)

**Gate first**: check `services.milestones` status (owner can send `/milestones`). If M1 is not
achieved, give the short "data still building" version: what was collected, what is missing.

## Inputs (owner sends screenshots, or read via ops endpoints if available)
`/stats` · `/labels` · `/drift` · `/goldweekly` · `/range XAUUSD` · `/range BTCUSD` · `/lab`

## Method (skills: evaluate-factor, drift-detection, kelly-criterion, risk-metrics)
1. EA: PF, expectancy, max DD vs the prop limits; is risk 0.5 % still right (Kelly frontier)?
2. Agents: which ≥ 10 cases are above / below 50 %? Muted ones — keep muted or retire?
3. Filters: "costing you" at n ≥ 10 → propose a backtest of loosening it (backtest-first).
4. Paper engines vs their backtest (gold weekly: replay 55 % / +0.56 % / PF 2.41).
5. Drift flags → cause (regime change? 23-hour US trading since 6-Dec?).

## Output
Five lines max per section, then **Decisions**: keep / mute / loosen / test next — each with the
evidence and sample size. Nothing is changed in the code without the owner's go.
