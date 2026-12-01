# Backtest 4: COT direction × quarterly-box entry and stop (Dec 2026)

**Pre-registered (2 Dec 2026, before running).**
- **Event:** a COT watch event. The crowd enters a 3-year extreme for the first week AND price is outside the yearly box on the contrarian side.
- **Entry:** a pullback into the quarterly box. The box is the body of the quarter's first monthly candle. Compared with entering at market.
- **Stop:** beyond the box by 1 × ATR20.
- **Exits:** 8 weeks, 2R or 3R.
- **Sets:** all 10 / focus 5 / other 5 (the other 5 added at the owner's request).

`scripts/quarterly_pullback_backtest.py`; 222 events, 2006–2026. Bonferroni for 6 variants: t ≥ 2.64.

## Result
| set | entry | exit | trades | avg R | win % | t | 2006–17 avg R | 2018–26 avg R (n) |
|---|---|---|---|---|---|---|---|---|
| **all 10** | pullback | **8 weeks** | 219 | **+0.76** | 32 | **3.22** | +0.89 | **+0.58** (92) |
| all 10 | market | 8 weeks | 222 | +0.76 | 33 | 3.26 | +0.90 | +0.56 (94) |
| all 10 | pullback | 2R | 219 | +0.16 | 41 | 1.67 | +0.34 | −0.09 |
| all 10 | pullback | 3R | 219 | +0.30 | 37 | 2.52 | +0.51 | +0.01 |
| focus 5 | pullback | 8 weeks | 115 | +1.51 | 41 | 3.74 | +1.58 | +1.39 (44) |
| other 5 | pullback | 8 weeks | 104 | −0.07 | 23 | −0.34 | +0.02 | −0.16 (48) |

**Per market (8 weeks):**
- CL +1.93R (8 trades), JPY +1.68 (34), XAG +1.65 (26), CAD +1.42 (24), NZD +1.04 (23), GBP +0.35 (24);
- CHF −0.02 (16), AUD −0.18 (29), EUR −0.27 (14), XAU −0.28 (21).

## What it shows
1. **The pullback entry adds nothing, because the price is already there.** 208 of the 222 events fire with price already inside or beyond the quarterly box on the right side. That is the consequence of requiring price outside the yearly box, so pullback ≈ market.
2. **The quarterly box earns its place as the stop location, with an 8-week hold.** With the stop just beyond it, the idea becomes a defined-risk trade: **+0.76R per event, positive in both halves.**
   - Fixed 2R / 3R targets cut the winners: the edge is a slow multi-week drift with a 32 % win rate and large winners.
3. **It is robust:**
   - Stop 0.5 / 1 / 1.5 / 2 × ATR × hold 4 / 8 / 13 weeks: **every all-10 cell is positive** (t 1.7–3.3), and every out-of-sample mean is positive.
   - 1 ATR / 8 weeks is the peak, with no cliff around it.
4. **Focus 5 vs other 5:** the split holds in every cell. The focus 5 were picked from these same 20 years, so the split is expected here. **Only the forward record can confirm it.**

## Caveats
- **Not new evidence:** these are the same events as backtest 1, now with a stop. Across all the COT research about 300 variants have been looked at.
- **Few trades:** 222 events in 20 years, about 11 a year across 10 markets.
- **Silver and crude data:** silver prices are Yahoo futures (flat-bar issues). The crude COT series in the history file differs from the live CFTC contract.
- **Holding costs:** swap over 8 weeks is not modelled. Some fade trades carry against the rate differential (e.g. long NZD vs USD, short JPY vs USD earns). Expect it to cost about 0.1–0.3R in the worst cases.

## Decision
- **COT watch live tracking now uses this exact trade:**
  - entry at the event close;
  - stop = beyond the quarterly box by 1 × ATR20;
  - graded −1R if any daily bar touches the stop, else at the 8-week close.
  - The record is kept in R as well as %.
- **Still shadow, no money.** Promotion needs about 60 graded forward events with a positive mean R, and focus 5 vs other 5 judged on forward data only.

---

## COT focus bot (Dec 2026)
`services/cot_focus_bot.py`. Runs every 4 h on weekdays; also `/focus` and `/ops/cot-focus`.

- **Watches the focus 5:** USD/JPY, USOIL, USD/CAD, NZD/USD and XAG/USD.
- **Trigger zones, in the pair's own prices:** for each COT side, where price must be (beyond the yearly box), plus the stop a trade would get now (quarterly box + 1 ATR).
- **States:**
  - **idle**: nothing near a trigger.
  - **primed**: COT within 10 points of an extreme AND price in or within 0.5 ATR of the matching zone. Friday's report could fire an event; the owner is told once.
  - **at extreme**: already there. A new event needs the index to leave the extreme and come back.
  - **in trade**: an open shadow trade.
- **Open shadow trades:**
  - checked daily against the stop; a touch is graded −1R at once;
  - +1R / +2R / +3R reached and "8 weeks up" are each reported once.
- **Council scoreboard:** promotion needs **≥ 60 graded focus events, mean R > 0 and t ≥ 2**, on the forward record only.
  - Until then the trade stays out of the council and the EA.
  - At that point a council seat is *proposed for review*, never switched on automatically.
