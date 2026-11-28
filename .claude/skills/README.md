# Quant skills for WildChance

Agent skills (instructions Claude Code follows when working on this repo) for quantitative
maths, validation and risk. Copied unmodified from:

- **ml4t/skills** (Apache-2.0, `LICENSE-ml4t-Apache-2.0`): lookahead-bias, data-leakage,
  point-in-time, backtest-overfitting, information-coefficient, transaction-costs,
  regime-awareness, deflated-sharpe, cpcv, purging-embargo, walk-forward-cv, drift-detection,
  evaluate-factor, triple-barrier, meta-labels, kill-switch, risk-metrics, stress-test
- **agiprolabs/claude-trading-skills** (MIT, `LICENSE-agiprolabs-MIT`): regime-detection,
  volatility-modeling, cointegration-analysis, correlation-analysis, kelly-criterion,
  position-sizing, exit-strategies, slippage-modeling, walk-forward-validation,
  options-pricing, market-microstructure-traditional

Reviewed 28-Nov-2026: no network calls unless a script is run with `--live` and the user's
own API key; examples written for crypto/Solana translate to our FX/metals/index markets.
Not used by the trading server itself — they guide development and research.

## Automation (added 29-Nov-2026)
- **ml4t/skills** (Apache-2.0): strategy-workflow, production-readiness, live-trading,
  monitoring-alerting, cost-model, sensitivity-analysis, tearsheet
- **agiprolabs/claude-trading-skills** (MIT): strategy-framework, signal-classification
- **WildChance custom**, unlocked by the 10-year roadmap (`/milestones`):
  incident-response (M0) · regime-router, execution-quality (M2) · ea-port, paper-to-live (M3) ·
  strategy-portfolio (M4) — on top of thesis-intake, backtest-first, reaudit (M0),
  weekly-review, pre-session-brief (M1), trade-postmortem (M2)
