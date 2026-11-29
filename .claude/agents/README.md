# Agents

Ten specialist agents picked from **The Agency** (github.com/msitarzewski/agency-agents, commit
8ae6164, MIT licence — see AGENCY_LICENSE). Copied as written, except the `name:` line, which is
changed to a kebab-case `agency-…` id so Claude Code can load it. They help with the build,
the review and the research. **They are not trading agents.** The council in `services/council.py`
is still the only voice in the trade path.

| agent | use it for |
|---|---|
| agency-investment-researcher | challenging a thesis (bear case first) before it goes into data/theses.json |
| agency-financial-analyst | scenario / sizing models, prop-firm drawdown budgets |
| agency-synthesist | turning a pile of research notes (docs/research) into one decision |
| agency-reality-checker | "is this really proven?" — defaults to NEEDS WORK; pairs with the backtest-first skill |
| agency-test-results-analyzer | reading pytest / backtest output for what actually changed |
| agency-code-reviewer | reviewing a PR before "merged N, reaudit" |
| agency-incident-response-commander | live problems (pairs with the incident-response skill) |
| agency-sre | Render uptime, cron jobs, the EA → app link |
| agency-database-reliability-engineer | Neon Postgres: migrations, backups, slow queries |
| agency-secrets-credential-engineer | keys in Render only; leak response |

Ask for one by name, e.g. "use the agency-reality-checker agent on the BTMM backtest".
The other ~320 agents in that repo (marketing, sales, game dev, …) were left out on purpose.
