---
name: incident-response
description: Something is wrong live — a rogue trade, the EA trading without the council, the bot silent, stale data, a drawdown spike. Stop the bleeding first (fail closed), find the cause, fix with a test, write it down. Use when the owner reports a problem during market hours.
---
# Incident response (unlocked at M0)

## 1. Stop the bleeding (minutes)
- Rogue / unexpected trades → tell the owner to switch **Algo Trading OFF** in MT5 now (one click
  stops every chart); close positions by hand if the prop limit is near.
- Confirm the gate fails CLOSED: `InpGateFailOpen=false` on every chart; `/bridge/gate` reachable.
- Bot silent / "owner only" → `/ops/telegram` (webhook URL, owner ids, which server answered).
- Data → public `/health` (db_reachable, data status), `/ops/errors`.

## 2. Find the cause (evidence, not guesses)
- The EA setup log (`/setups`) and journal around the time; the council verdict for that card.
- Recent merges touching the path; restarts / deploys (two services sharing a token?).
- Past incidents: rogue EURUSD without council (fail-open path), owner lock (stray service took the
  webhook), "different loop" 500s (asyncio.run in threads), stale-close IC artefact.

## 3. Fix + prove
Code fix with a regression test that reproduces the incident; reaudit; PR.

## 4. Write it down
One paragraph in the PR: what happened, impact, root cause, fix, how we'd see it sooner next time
(a checklist line, an alert, a drift flag).
