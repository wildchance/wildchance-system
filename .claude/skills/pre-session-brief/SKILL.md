---
name: pre-session-brief
description: Before London or New York — one line per market with bias, leg, reach left, events and what cancels the idea, built from the theses, waves, range map, OU, order flow and the calendar. Use when the owner asks for a brief, a plan for the session, or "what are we trading today".
---
# Pre-session brief (unlocks at M1)

**Gate first**: check `services.milestones` (or `/milestones`). Locked → give theses + calendar only.

## Build it from
- `services.thesis.run(sym)` for every thesis market (best bias, leg, medium bias)
- `services.elliott.for_symbol` (W1/D1, aligned?) · `services.range_map.for_symbol` (week used %,
  reach, profile + conditions) · `services.ou.for_symbol` (reverting / trending)
- `services.orderflow_l3.status()` for BTC · `services.vol_regime` via `regime.compute`
- econ calendar: high-impact events in the next 12 h

## Format (phone-sized)
`MARKET · bias (conviction) · leg · week used % · reach ↑/↓ · trade idea · cancel above/below · event`
Max 8 markets, strongest alignment first. End with: "Bias ≠ entry — trigger + council GO."
Respect the owner's discretion: the brief frames the session; the owner's live read decides.
