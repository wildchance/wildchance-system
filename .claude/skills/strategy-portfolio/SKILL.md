---
name: strategy-portfolio
description: Allocate risk across engines, markets and accounts as the system scales — correlation clusters, risk parity, prop-firm drawdown budgets, copier sizing. Use when more than one engine is live, before adding accounts, or when the owner asks how to scale.
---
# Strategy portfolio (unlocks at M4 — first prop challenge passed)

Gate: `services.milestones` (M4). Locked → show current exposure only.

## Method
1. Inventory: live engines × markets × accounts, each engine's live PF / DD / correlation of daily
   P&L (correlation-analysis).
2. Budget: the prop daily loss limit (e.g. 3 %) is the hard budget — worst-case simultaneous loss
   of open risk must stay below ~⅓ of it. Clusters (indices, metals, JPY, USD-base, USD-quote)
   count as one bet (the EA already allows one trade per cluster).
3. Weights: risk parity across engines by their live volatility; Kelly frontier as the ceiling
   (never above half-Kelly); TradingCalc for exact numbers.
4. Accounts: the copier mirrors the master by risk %, not by lots; check each account's own limits.
5. Output: a table of risk % per engine × market × account, and what changes at the next milestone.
