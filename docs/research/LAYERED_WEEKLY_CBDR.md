# Backtest 3: layered weekly setups (Dec 2026)

**Owner's idea.** Layer the CBDR boxes:
- **Layer 1:** Monday's range each week.
- **Quarterly box:** the body of each quarter's first monthly candle, the "accumulation" candle, creating extensions inside the yearly box.
- **Yearly box:** the Q1 body.

Pick the trend with a **Markov regime** plus a **higher-timeframe Elliott trend** (and the COT watch). Target the move that **68.2 %** of weekly setups reach.

**Answer.** No version works. All **66 variants lose money**, in-sample (2006–2017) and out-of-sample (2018–2026). The layers and the biases do not rescue the **Monday-range breakout**, which loses on its own (baseline −0.03R to −0.11R per trade).

## Method
`scripts/layered_weekly_backtest.py` (point-in-time; every input uses data up to that Monday only)
- **Data:** 10 COT markets, 9,459 weeks; flat or bad Monday bars dropped.
- **Biases:**
  - **E**: the system's own Elliott reader (`services/elliott.py`, W1 + D1), replayed weekly. It has a view in 7,508 weeks.
  - **M**: a Markov chain on weekly states (up / flat / down at ±0.5 weekly ATR). The transition matrix comes from the past 156 weeks; the direction is the likelier next move. 3,537 weeks.
  - **C**: COT watch active (an event in the last 8 weeks). 1,421 weeks.
  - Combinations: E+M and E+C.
- **Location layers:** discount (≤ 0.5 of the box) for longs, premium (≥ 0.5) for shorts, in:
  - **Y**: the yearly box;
  - **Q**: the quarterly first-month box (usable once that month closes);
  - **Y+Q**: both.
- **Trade:** break of Monday's extreme in the bias direction; stop at the other side of Monday (1R = Monday's range).
  - **T68 target:** the reach beyond the break that 68.2 % of in-sample setups achieved (≈ 0.4–0.75 Monday ranges), frozen and applied out-of-sample.
  - Also a fixed 1-range target.
  - A day touching both the stop and the target counts as a loss.
- **Variants:** 66; Bonferroni needs t ≥ 3.37.

## Results (selected; full output from the script)
| set | bias | layers | OOS trades | OOS avg R (T68) | OOS win % (T68) | OOS avg R (1R) |
|---|---|---|---|---|---|---|
| all 10 | Elliott | none | 2,305 | −0.117 | 55 | −0.083 |
| all 10 | Elliott | Y+Q | 126 | −0.167 | 53 | −0.138 |
| all 10 | Markov | none | 1,193 | −0.123 | 55 | −0.078 |
| all 10 | Markov | Q | 581 | −0.128 | 53 | −0.088 |
| all 10 | COT | Q | 279 | −0.080 | 59 | **+0.011** |
| all 10 | Elliott+Markov | Q | 118 | −0.084 | 51 | −0.057 |
| focus 5 | Markov | Q | 255 | −0.045 | 59 | −0.013 |
| focus 5 | COT | Q | 122 | −0.111 | 55 | **+0.012** |
| baseline | every week, long | none | 2,961 | — | — | −0.069 |

## Why it fails
- **The "68.2 %" target is hit only about 55 % of the time,** because in many weeks the stop at Monday's other side is hit first. A target of ~0.55 R against a 1R stop needs a win rate above 65 %.
- **Trend biases do not pick the side of the weekly break.** Elliott and Markov biases are slightly *worse* than chance at Monday breakouts. Weekly breakouts in trends often fail and reverse inside the week.
- **The quarterly box helps a little.** It is the best layer in most rows, and COT + Q is the only row near break-even. Nothing comes close to significance.

## What this means
- **The weekly Monday-breakout entry should not be built,** with any layer stack.
- **The COT watch's own 8-week hold stays the lead.** Its edge is a multi-week drift, not a weekly breakout.
- **A different, pre-registered next test:** enter on a **pullback into the quarterly box in the COT direction** (a limit at the box, stop beyond it), instead of a Monday breakout. That tests whether the layers work as entry locations rather than breakout triggers.
- **The focus 5 (JPY, CL, CAD, NZD, XAG)** were named on 2 Dec 2026, before any forward data. `cot_watch` now keeps their forward record separate from the other 5, which is the fair way to confirm them.
