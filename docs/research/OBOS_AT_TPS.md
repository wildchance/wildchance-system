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
