# COT extremes, with and without the yearly CBDR box (Dec 2026)

**Question.** When speculators are at a 3-year positioning extreme, does price reverse? And does it work better when price is also outside its yearly CBDR (Q1 body) box?

**Answer.** No variant passes. COT extremes alone show **no edge**. Adding the CBDR box roughly **doubles** the per-trade result and the sign holds in both halves of the data, but it is still short of significance. This is a **lead to shadow-track, not a rule.**

## Data and method
- **COT:** the owner's statements, 2006 → 24 Nov 2026, for EUR, GBP, JPY, CHF, CAD, AUD, NZD, gold, silver and crude. Saved as `data/cot_history.csv.gz`.
- **Prices:** Yahoo daily, 2006 → 1 Dec 2026. JPY, CHF and CAD are inverted so that "up" means the futures currency strengthens.
- **Point-in-time:**
  - A report dated Tuesday is published on Friday, so entry is the Friday close.
  - The COT index uses only the past 156 weeks (at least 52).
  - The year's CBDR box is used only after Q1 closes; Jan–Mar uses the previous year's box.
- **Signal:** the first week the index enters an extreme (not every week it stays there). That gives about 38 events per market in 20 years.
- **Variants:** who (speculators / leveraged funds / commercials) × threshold (5, 10, 20) × fade or follow × hold (4, 8, 13 weeks) × CBDR filter = **216 variants**. Bonferroni: |t| ≥ **3.68** is needed.
  - CBDR filters: none / discount-premium half / outside the box / deep (≤ −0.5 or ≥ 1.5 box).
- **Scoring:**
  - Return is in the signal direction, minus the market's own average drift over the same hold, minus costs (FX 2 bp, metals and oil 5–8 bp).
  - Results are scaled by the expected move (ATR × √days) so that markets pool fairly.
  - In-sample 2006–2017 vs out-of-sample 2018–2026.

## Main result: fade the speculators at 10/90

| hold | CBDR filter | trades | edge (z) | t | hit % | avg ret % | IS t | OOS t (n) |
|---|---|---|---|---|---|---|---|---|
| 4 w | none | 385 | 0.041 | 1.01 | 50 | 0.19 | 1.25 | 0.03 (152) |
| 8 w | none | 382 | 0.039 | 0.93 | 55 | 0.26 | 0.99 | 0.27 (149) |
| 8 w | discount/premium half | 303 | 0.062 | 1.36 | 55 | 0.69 | 0.90 | 1.04 (121) |
| **8 w** | **outside the box** | **219** | **0.107** | **1.95** | **59** | **0.64** | **1.46** | **1.28 (91)** |
| 8 w | deep (±0.5 box) | 127 | 0.110 | 1.60 | 59 | 0.73 | 1.15 | 1.10 (53) |
| 13 w | none | 380 | 0.038 | 0.91 | 52 | 0.51 | 1.36 | −0.26 (147) |
| 13 w | outside the box | 218 | 0.082 | 1.46 | 55 | 0.77 | 1.32 | 0.69 (90) |

- **COT alone ≈ nothing:** t ≈ 1, and out-of-sample it is close to zero.
- **COT plus outside the CBDR box (8 weeks):** the edge per trade is 2.7×, the hit rate goes 55 % → 59 %, and the sign is positive in both halves. But t = 1.95 is well under 3.68.
- **The best raw t (2.6) is "follow specs at 5/95, deep box", but on only 11 trades.** That is noise.
- **Following the crowd and commercial extremes** show nothing that survives.

## By market (fade 10/90, 8 weeks)
- **Gains outside the box:**
  - JPY: z 0.16 → **0.41** (34 trades);
  - crude: 0.02 → 0.37 (9 trades);
  - CAD, NZD, AUD and silver: about 0.1–0.2.
- **EUR loses:** −0.40 with no filter and −0.23 outside the box. Fading euro crowds has cost money; euro positioning trends.
- **Gold and CHF:** about zero.

## Today (report of 24 Nov, published Fri 27 Nov)
Markets where speculators are at an extreme AND price is outside the yearly box:
- **AUD:** spec index 0 (crowded short), box position −0.09 → the fade side is **long AUD**.
- **NZD:** spec index 2, box position −0.68 → **long NZD**. This is against the open NZD/USD SELL, so it is worth knowing.
- **Silver:** spec index 6, box position −0.41 → **long silver**.
- **CHF:** spec index 99 (crowded long) but inside the box → no combo.

These are states, not first-week events, and the rule is unproven. Treat them as context only.

## Decision
- **Do not** add COT extremes to the council or to alerts.
- **Shadow-track** "fade specs at 10/90 + outside the box, 8-week hold": record each new event and grade it after 8 weeks. Revisit at **~60 new events** or when the pooled t passes 3.
- **Rerun:**

  ```bash
  python -I scripts/cot_extremes_fetch.py DIR
  python -I scripts/cot_extremes_backtest.py . DIR
  ```

---

# Backtest 2: the Monday range after each COT release (Dec 2026)

**Question.** After each COT release, the following Monday's high–low is the week's box (1 unit = Monday's range). How far does Tuesday–Friday run beyond it? Does a COT extreme, alone or with the yearly CBDR box, tell us which side runs further?

**Answer.** No. A COT extreme does not change which side of the Monday range the week extends. A breakout of Monday's range, traded either way, loses slightly after the conservative daily-bar rule. The useful result is the **distribution of weekly reach**, which sets realistic weekly targets.

## Method
`scripts/cot_monday_range_backtest.py`
- **Data:** 10 markets, 2006–2026, 9,278 weeks; 1,653 of them in a COT extreme.
- **Excluded weeks:**
  - weeks where Monday was a holiday;
  - weeks where Monday's range was under 30 % of the prior 20-day average range (bad or flat bars).
- **Signal:** fade speculators at an index extreme of 10/90 over 3 years.
- **Box filter:** price outside the yearly Q1 body box on the signal side.
- **Breakout trade:**
  - enter on the break of Monday's extreme;
  - stop at the other side of Monday's range (1R);
  - target +1 or +2 Monday ranges beyond the break, otherwise exit at Friday's close;
  - a day that touches both the stop and the target counts as a loss.

## How far the week runs beyond Monday (all weeks)
| Beyond Monday's high (or low) by… | 0.5 range | 1 range | 2 ranges |
|---|---|---|---|
| share of weeks, up side | 49 % | 33 % | 15 % |
| share of weeks, down side | 48 % | 32 % | 14 % |

The median extension is **0.47 Monday ranges** on each side. A target 1 Monday range beyond the break is reached about one week in three; 2 ranges about one in seven.

## Does COT (± the yearly box) pick the side?
| Weeks | n | reach ≥1 with the signal | reach ≥1 against | breakout 1R: avg R (t) | breakout 2R: avg R (t) |
|---|---|---|---|---|---|
| baseline (up side) | 9,278 | 33 % | 32 % | −0.055 (−4.9) | −0.020 (−1.5) |
| COT extreme, fade side | 1,653 | 35 % | 31 % | −0.068 (−2.6) | −0.027 (−0.8) |
| COT extreme, crowd side | 1,653 | 31 % | 35 % | −0.086 (−3.2) | −0.037 (−1.1) |
| **COT extreme + outside yearly box, fade side** | 1,008 | 35 % | 32 % | −0.057 (−1.7) | −0.037 (−0.9) |
| same, 2006–2017 / 2018–2026 | 564 / 444 | 35 % / 35 % | 31 % / 33 % | −0.09 / −0.02 | −0.06 / −0.01 |

- **The fade side reaches 1 range about 35 % of the time vs 31 % against.** That is a small tilt, consistent with backtest 1, but **not enough to pay for a Monday breakout**.
- **No breakout version makes money.** The daily-bar rule (both hit = loss) costs about 0.05R, so a true intraday test could be close to break-even. It would still not be an edge.
- **Per market:**
  - EUR (−0.25R) and gold (−0.32R at 2R) lose.
  - CHF (+0.18R, 50 trades) and NZD (+0.08R) are slightly positive.
  - Nothing is significant.
- **Silver is excluded as a data problem.** Its Monday breakout makes money **both long and short every week** (t 3.8 / 2.8), which is impossible for a real edge. Yahoo's silver futures have hundreds of flat Monday bars and contract-roll gaps. Silver needs spot data (EA XAGUSD bars) before any test.

## Decision
- **No Monday-range COT rule.**
- **Use the reach table for planning targets.** Beyond Monday's extreme, 0.5 range ≈ a coin flip, 1 range ≈ 1 in 3, 2 ranges ≈ 1 in 7. Runners past 2 Monday ranges are rare inside one week.
- **Keep shadow-tracking backtest 1's lead:** COT extreme + outside the yearly box, 8-week hold.

---

## Live tracking: COT watch (Dec 2026)
`services/cot_watch.py`; runs Sat 01:15 UTC; also `/cot` and `/ops/cot-watch`; shown as a tile on `/terminal/rates`.

- **Markets:** EUR/USD, GBP/USD, USD/JPY, USD/CHF, USD/CAD, AUD/USD, NZD/USD, XAU/USD, XAG/USD, USOIL.
- **COT data:** weekly from the CFTC public API (legacy, non-commercial; free, no key). It matches the owner's history file exactly for 9 markets.
  - Crude uses NYMEX WTI (067651). The owner's file holds a different crude series, so the crude index differs from the backtest.
  - If the API is down, the tracker falls back to the owner's file.
- **Event:** the first week the crowd enters a 3-year extreme AND the traded pair is outside its yearly box on the contrarian side.
  - The event is recorded at that day's close and graded after 8 weeks.
  - The owner gets a message on each event and each grade. Nothing reaches the council or the EA.
- **Review:** at ~60 graded events, or once the live record's pooled t passes 3.
