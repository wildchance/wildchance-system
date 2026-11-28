---
name: reaudit
description: The "merged N, reaudit" routine — sync the branch, run tests, and audit the newest changes for live-trading risks (lookahead, warm-up replays, fail-open paths, stray services, data artefacts). Use whenever the owner says "merged …, reaudit".
---
# Reaudit (unlocked at M0)

## Steps
1. `git fetch origin main && git merge --no-edit origin/main`, `python -m pytest -q`, push the branch.
2. Read the diff of what was just merged. For each new engine / gate ask:
   - **Fail closed?** If a dependency errors, does it BLOCK (council, EA gate) — never trade.
   - **Point-in-time?** No future bars, no stale "front" contracts, no mixed-close-time data.
   - **First run?** Does replaying history send cards or pollute ledgers? (warm-up silently)
   - **Load?** Cached (6 h / 30 min), not refetching per council check.
   - **Restarts / two services?** Webhook owner, owner ids, background streams (one per process).
3. Live sanity where reachable: `https://wildchance-system.onrender.com/health` (public).
4. Fix what you find (with a test), commit, PR. If nothing: say so plainly — no PR.
5. Reply short: merged ✅, tests N passed, findings, next owner steps, then
   **👉 Merge: <url>** when a PR exists.
