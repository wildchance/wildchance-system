# Overbought / oversold near the recent TPs (checked 2 Dec 2026)

**Question (owner).** Should the overbought / oversold alerts have triggered near the recent TPs, or been used as confluence?

**The alert we have:** "Close partials" (`signal_tracker.partial_alerts`). When a winning open trade's **1h z-score (20 bars) reaches ±2 in its favour** (a sell → oversold, a buy → overbought), the owner is told to bank 50 % and move the stop to entry. Sent once per trade.

## What the 1h data says (Yahoo hourly; card times approximate for the older trades)
| trade | z ±2 first flagged | pips there | TP hits | best |
|---|---|---|---|---|
| NZD/USD SELL 0.54552 (30 Nov) | 30 Nov 09:00, z −2.2 | +14 | TP1 12:00 (+23) | +42 (TP2 missed by ~4) |
| EUR/NZD BUY 2.00149 (29 Nov) | 30 Nov 07:00, z +2.5 | +32 | TP1 12:00 (+53) | +90 (TP2 2.01211 missed, high 2.0105) |
| EUR/USD SELL 1.09637 | 25 Nov 06:00, z −2.25 | +24 | TP1, TP2 | +96 (TP3 missed by a few pips) |
| EUR/CHF SELL 0.91413 | 27 Nov 16:00, z −2.3 | +3 | none | +30 |

RSI-14 (≤ 30 / ≥ 70) flagged the same trades, usually even earlier.

## Findings
1. **The alert could never fire on NZD/USD, EUR/NZD or EUR/CHF.** It read only the hourly z-scan, which watches 12 markets (USD/JPY, EUR/USD, GBP/USD, USD/CAD, AUD/USD, USD/CHF, EUR/JPY, GBP/JPY, XAU, XAG, NAS100, US30).
   - **Fixed:** every open trade now gets its z-check, from free 1h closes (EA bars, then the pool; never TwelveData) when the scan does not cover it.
2. **The stretch warned early, not at the TP.** On the two Q4 trades that stalled short of TP2, z hit ±2 **3–5 hours before TP1**. Banking half at the flag would have banked less than TP1 (14 vs 23 and 32 vs 53 pips).
   - As **confluence** it was right: the stretch preceded the stall, and price never made TP2.
3. **No rule change without a test.** "Bank at the z-flag" vs "bank at TP1 and tighten when z ≥ 2 near TP2" is a testable choice. Four live trades are anecdotes.
   - Pre-registered next test: on the full signal history, after TP1, does a z ≥ 2 stretch within 0.5R of TP2 predict a stall (TP2 missed) more often than no stretch?

---

## Test result: does an overbought / oversold reading near TP2 predict a stall? (2 Dec 2026)
`scripts/obos_tp2_stall_check.py` (pre-registered).

**Replica of the sniper geometry.** The live signal history is in production, so the test uses a replica:
- 10 markets (9 FX pairs + gold), Yahoo 1h, Dec 2024 → Dec 2026;
- a long and a short every day at 08:00 UTC;
- R = 2.5 × hourly ATR(24); TP1 = 1R → stop to breakeven, TP2 = 2R, max 72 h.

**The moment tested:** the first hour price is within 0.5R of TP2 after TP1. 2,474 such trades; **overall only 25 % stalled**.

| reading at that moment | stalled when stretched | stalled when not | z | bank there vs hold |
|---|---|---|---|---|
| A: 1h z-score ≥ 2 in favour (the live alert) | 24 % (n 1,613) | 27 % (n 861) | −1.6 | −0.003R |
| B: RSI-14 ≥ 70 / ≤ 30 | 24 % (n 1,678) | 28 % (n 796) | −1.7 | −0.014R |
| C: the live rule, bank ½ at the FIRST z ≥ 2 in profit (paired) | — | — | — | **−0.005R** (t −1.0); better 22 %, worse 46 % |

**Answer: no.** A stretch near TP2 does not predict a stall. If anything it is momentum: stretched trades stall slightly *less*. Banking at the flag is neutral: it trims risk, not edge. Once a trade is within 0.5R of TP2 it reaches TP2 three times in four. **Hold to TP2.**

The "close partials" alert stays as optional risk control. Its message now quotes these numbers instead of implying an edge.

---

## TP1 → retest of the entry → continuation: worth a re-entry? (2 Dec 2026)
**The owner's EUR/NZD BUY, 1 Dec:** TP1 hit, price came back near the entry (breakeven held) and pushed again toward TP1.
`scripts/tp1_retest_check.py`, pre-registered. Sniper-geometry replica, 10 markets, 1h, 2 years; TP1 1R → breakeven, TP2 2R.

| re-entry after TP1 | n | avg R | win % | 2024–25 / 2026 |
|---|---|---|---|---|
| **confirmed:** pullback to ≤ 0.25R above entry, then a close back above that bar's high (stop below the retest low, target TP2), 120 h | 1,053 | **+0.007** | 40 | +0.03 / −0.04 |
| same, 72 h | 834 | −0.026 | 41 | −0.01 / −0.06 |
| **limit:** resting buy at entry + 0.25R, stop entry − 0.5R, target TP2 (taken whether or not it bounces) | 3,752 | **−0.016** | 34 | +0.03 / **−0.11** |

With a minimum stop of 0.25R or 0.5R (spread realism) the confirmed re-entry stays at ≈ 0.

**Two bugs were caught and fixed before trusting any number:**
1. The first version took the retest low from the **whole** pullback, i.e. future bars (lookahead). That made the re-entry look like +0.28R.
2. The "random bar in the zone" control was sampled only where a bounce followed (selection bias). That made it look like +1R.

**Answer:** re-entering a held retest has **no edge**. Half the retests continue, half fail.

**What is built instead:** `signal_tracker.retest_held`.
- On a trade already past TP1, a held retest (pullback to ≤ 0.25R above entry, breakeven untouched, then a close back beyond the retest bar) sends the owner one "🔁 retest held — runner alive, hold, do NOT add" message.
- It is marked in `/signals`.
- It is counted forward (`summarise()["retests"]`: held / went on to the next TP / failed), so our own signals can confirm or kill the pattern.
