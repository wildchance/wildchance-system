---
name: trade-postmortem
description: Review one trade the owner took or skipped against what the system saw — council votes, labels, profile, range, regime — and log one lesson. Use when the owner shares a trade screenshot, a P&L, or asks "why did this lose / win".
---
# Trade post-mortem (unlocks at M2 — 30 EA trades, PF ≥ 1.2, max DD ≤ 6 %)

**Gate first**: check `services.milestones`. Locked → a quick factual review only, no lesson log.

## Steps
1. Read the screenshot: market, side, entry, stop, exit, time (convert to New York).
2. What the system saw at entry time (point-in-time): council verdict + votes (signal tracker /
   EA setup log), weekly profile + conditions, range used %, vol regime, OU state, Elliott read.
3. What happened: triple-barrier label of that setup (TP1 first / stop first / timeout).
4. Classify: good trade / bad outcome · bad trade / good outcome · rule broken · system missed it.
5. One lesson, one sentence. If the same lesson repeats 3 times → propose a rule and send it to
   backtest-first.

The aim: turn the owner's discretionary edge into measured, repeatable rules — never to second-guess
it without evidence.
