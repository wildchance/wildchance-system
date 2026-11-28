---
name: paper-to-live
description: The promotion checklist that moves a paper-tracked engine to live money in stages — parity, risk, kill switch, staged size, review points. Use when an engine's milestone is reached (e.g. M3 gold weekly) or the owner asks to "go live" with a strategy.
---
# Paper → live (unlocks at M3)

Gate: `services.milestones` (M3 for gold weekly; each new engine needs its own ~30-trade proof).

## Checklist
1. **Evidence**: ≥ 30 paper trades, live PF and win % within ~25 % of the backtest replay, no
   drift flag, max DD inside the prop limits.
2. **Parity**: EA port passes its parity test (ea-port).
3. **Risk**: start at **25 % size** (0.125 % risk) for 10 trades → 50 % for 10 → full 0.5 %.
   Each step only if live results stay inside the paper band.
4. **Kill switch**: auto-pause the engine after 3 consecutive losses or −2 % engine drawdown;
   owner alert; resume only by owner (kill-switch skill).
5. **Monitoring**: engine line in the morning checklist; drift watch on its live P&L; weekly review.
6. **Rollback**: one input flag turns it off; document it in the PR.
Skills: production-readiness, live-trading, monitoring-alerting, kill-switch.
