# Gold–silver divergence / correlation as a gold reversal signal (tested 29 Nov 2026)

**Idea:** find gold reversals from gold–silver divergence and correlation.
**Data:** Yahoo GC=F / SI=F daily 2000 → Nov 2026; hourly Dec 2024 → Nov 2026.
Costs 0.03 R; entry next bar open; stop beyond the gold sweep extreme.

## 1. SMT divergence (gold sweeps an N-bar low/high, silver does not) vs the same sweeps without divergence
| test | divergence | no divergence (control) |
|---|---|---|
| D1, N 10, sweep, 3R | 408 · +0.10 R · PF 1.14 | 545 · −0.01 R · PF 0.99 |
| D1, N 20, sweep, 3R | 320 · +0.06 R | 354 · −0.01 R |
| D1, N 20, sweep + reclaim, time exit | 234 · −0.11 R | 165 · +0.12 R |
| H1, N 24, sweep + reclaim, 2R | 454 · +0.02 R | 392 · +0.01 R |
| H1, N 48, sweep, 3R | 493 · −0.23 R | 363 · −0.20 R |

16 variants per timeframe; divergence beats the control in some and loses in others, never by
more than noise. **No edge — not built.**

## 2. 20-day gold/silver return correlation → does gold's 20-day trend reverse in the next 20 days?
| correlation | samples (every 5 days) | reversal |
|---|---|---|
| < 0.5 (breakdown) | 23 | 74 % |
| 0.5–0.75 | 242 | 48 % |
| 0.75–0.9 | 455 | 48 % |
| > 0.9 | 116 | 61 % |

Extremes of correlation precede more reversals, but the samples overlap (20-day windows
every 5 days) — the breakdown cell is ~10 independent episodes. A lead to watch, not a signal.

## 3. Gold/silver ratio z-score (1 y) → gold's next 20 days
No monotonic relation (z < −2: +2.1 %, −2…−1: −0.7 %, +1…+2: +1.3 %, > +2: +1.1 %; all +0.8 %).
The ratio stays a pairs tool (services/gold_silver_pairs), not a gold direction signal.

## Episode-level recheck (2 Dec 2026)
The 74 % reversal rate came from overlapping 20-day windows sampled every 5 days.

**Counted once per independent breakdown episode:** the correlation falls below 0.5 after being ≥ 0.6, and gold's next 20 sessions are graded. Yahoo daily 2006–2026: **14 episodes, 5 reversed (36 %)**, below the 48 % base. **The lead does not survive.**

It is still tracked forward on the gold forward desk (cheap). It is labelled "unconfirmed", and every alert quotes both numbers.
