---
name: thesis-intake
description: Turn the owner's chart screenshots + market read (Elliott count, Bollinger/CBDR map, levels, events) into a tracked WildChance thesis and owner plans. Use when the owner shares a chart idea, a wave count, a bias for a market, or says "add this as info / thesis / plan".
---
# Thesis intake (unlocked at M0)

The owner trades with 8+ years of screen time and hedge-fund process. This skill makes every idea
of theirs **structured, live-checked and scored** — never a loose note.

## Steps
1. **Read the charts** (Read each image). Write down: market, timeframe, the count / map, every
   price level shown, the event dates (FOMC, NFP…), and what would prove it wrong.
2. **Get live prices** before trusting levels (Kraken/Binance public API, or the pool via
   `services.signal_lab._daily`). Note where price is now vs each level.
3. **Cross-check with the system** (as data, not authority):
   - `services.elliott.read(bars)` — W1/D1 wave read and targets
   - `services.range_map.build(bars)` — expected reach left this week / month / year
   - `services.ou.fit_prices(closes)` — reverting or trending
   Say where they agree with the owner and where they don't.
4. **Write the thesis** into `data/theses.json` (schema: `since`, `title`, `count`, `levels`
   {floor, pivot_low, pivot_high, line}, `event`, `scenarios` [{key, side, weight, name, targets}],
   `sources`). Pick floor / pivot / line so `services.thesis.leg()` reads the CURRENT leg correctly —
   test it with the live price.
5. **Write plans** into `data/owner_plans.csv` only for zones the owner wants traded (side, zone,
   invalidation, targets, valid_from/until, label).
6. **Sanity**: targets within the yearly expected reach? invalidation on the right side? a big
   move against reality (e.g. −40 % in 3 weeks) → say so plainly and suggest staging targets.
7. Tests: `python -m pytest -q`, add a test that the new thesis loads and its leg reads right.

## Reply
A short table of scenarios / levels, the system cross-check, your honest view, then the PR link.
Never store the owner's personal details in the repo.
