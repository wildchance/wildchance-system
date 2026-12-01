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
