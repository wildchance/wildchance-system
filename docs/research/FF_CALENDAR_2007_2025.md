# Forex Factory calendar 2007–2025 — what it is and what it showed (29 Nov 2026)

**Data.** Public Hugging Face snapshot `Ehsanrs2/Forex_Factory_Calendar` (83,427 rows,
2007-01-01 → 2025-04-07). Built into `data/ff_history_2007_2025.csv.gz` (high, medium and
holiday rows; 43k) by `scripts/ff_history_build.py`; read with `services/ff_history.py`.
Research only — the live calendar is unchanged.

**Data problems found and handled**
- ~30 % of rows carry no time (stamped 00:00 Tehran), incl. most NFP / CPI / FOMC. Read
  naively they sit at 19:30–20:30 UTC on the *previous* day. Fixed: keep the date; infer a
  time only from the event's consistent home-market clock (NFP → 08:30 New York, DST-correct);
  otherwise date-only (`time_src = none`, ~8k rows incl. most FOMC statements).
- The `Previous` column is FF's revised value → renamed `previous_revised`; not point-in-time.
- The dataset card warns forecasts and times may have been edited afterwards → day-level use.

**News days on gold (PAXG 30-min, Aug 2020 → Apr 2025, NY days)**
| | mean day range |
|---|---|
| quiet days | 1.52 % (n 533) |
| any USD high-impact day | 1.58 % (n 669) |
| NFP / CPI / FOMC days | 1.83 / 1.74 / 1.90 % |

A blanket "USD red-folder day" blackout does not help the gold engines: London-breakout
entries on red days did *better* (PF 0.87) than on quiet days (PF 0.64). The real movers
are the big three (NFP, CPI, FOMC: +15–25 % range) — the existing timed blackout around them
stays; nothing is widened.

**Out-of-sample check of the paper engines (the bigger finding)**
Same code as `services/paper_strats.py` / `gold_weekly_swing.py`, replayed on the five years
*before* they were designed (gold on spot hours only — PAXG weekend bars removed):

| engine | design year (late 2025–2026) | Aug 2020 → Apr 2025 |
|---|---|---|
| Gold London breakout | 226 · 53 % · PF 1.42 | 644 · 44 % · −0.05 % · PF 0.84 |
| Gold turtle soup | 27 · 52 % · PF 2.45 | 111 · 32 % · −0.02 % · PF 0.97 |
| Gold weekly swing | 29 · 55 % · PF 2.41 | 125 · 32 % · −0.12 % · PF 0.71 |
| BTC Monday breakout | 18 · 83 % · PF 3.87 | 104 · 47 % · −0.83 % · PF 0.64 (Aug 2020–Oct 2025) |

Year by year the gold engines are flat or negative every year except 2022 and 2026. The
edge looks tied to the current high-volatility gold regime (or fitted to it). Caveats: PAXG
was thin in 2020–21 and its 30-min bars differ from spot; the 2023–24 years (liquid PAXG)
are still negative. Decision: engines stay on paper; no EA port (M3) on the one-year
backtest alone. Next test: condition each engine on the vol regime / OU state
(regime-router) and see whether the 2026 edge reappears in matching regimes of earlier years.
