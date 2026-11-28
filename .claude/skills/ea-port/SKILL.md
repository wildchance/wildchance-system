---
name: ea-port
description: Port a proven Python engine (e.g. the gold weekly swing) into the MT5 EA (MQL5) with exact logic parity, safe defaults and a parity test against the Python replay. Use when a paper engine reaches its milestone and must trade through the EA.
---
# EA port (unlocks at M3 — the engine proved itself on paper)

Gate: `services.milestones` (M3). Locked → write the port plan only.

## Rules
1. **Parity first**: same day boundary (New York), same bars (completed bars only), same ATR /
   trend / VWAP maths. List every Python constant and its MQL5 input with the same default.
2. **Safe defaults**: new engine OFF by default (`InpUse<Engine>=false`), owner switches it on;
   still passes the council gate (fail closed) and the prop guards; risk-% sizing with the vol
   stop multiplier; one trade per side per period; magic number + comment tag per engine.
3. **Declare globals before use** (MQL5 compiles top-down); no auto chart opening.
4. **Parity test**: export the EA's decisions on a fixed bar file (or log them) and compare with
   the Python replay (`services.gold_weekly_swing.step`) — entries, exits and P&L must match.
5. Bump `#property version` + HUD title + `tests/test_ea_gate.py` + the ops hint; send the .mq5.
6. Promote gradually (see paper-to-live).
