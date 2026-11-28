---
name: regime-router
description: Decide which WildChance engine should run on which market right now — trend engines in trends, mean-reversion in reverting markets, nothing in dead-quiet — from the vol regime, OU state, Elliott alignment and range map. Use when adding an engine, when an engine underperforms, or when the owner asks "which strategies fit this market now".
---
# Regime router (unlocks at M2)

Gate: `services.milestones` (M2). Locked → describe the current regimes only, change nothing.

## Map (evidence so far)
| Regime read | Engines that fit | Engines to pause |
|---|---|---|
| OU TRENDING + Elliott aligned (wave 3 / trend leg) | gold weekly swing, trend-filtered breakouts | Bollinger fades, meanrev votes |
| OU REVERTING (half-life ≤ 15 d) | Bollinger ±2σ fades (TP at OU mean, time stop 2×HL), pairs | breakouts |
| Vol LOW + contracting | none — quiet filter blocks | everything |
| Vol HIGH/EXTREME | same engines, stop ×1.2–1.4, risk ×0.85–0.6 (already automatic) | — |
| Range map: week ≥ 95 % used in the trade's direction | — | chasing entries (gate already blocks) |

## Method
1. Pull per-market reads: `regime.compute`, `ou.for_symbol`, `elliott.for_symbol`, `range_map.for_symbol`.
2. Check each engine's labelled results BY REGIME (triple-barrier labels + regime at entry). Only
   route an engine away from a regime when its record there is bad at n ≥ 10 (backtest-first).
3. Propose routing changes as a table; implement as council routing / engine guards with tests.
