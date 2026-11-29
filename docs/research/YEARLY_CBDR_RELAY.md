# Yearly CBDR "relay" — break dev → retest → hold runners (tested 29 Nov 2026)

**Idea (owner):** once a year's projection reaches dev 4, price breaks it, retests and
"relays" the trend into the next year — so hold runners long-term instead of cashing out.

**Data:** Yahoo daily bars 2000 → Nov 2026, 16 markets (gold, silver, 9 FX, DXY, SPX, NDX,
DJI, BTC) → 348 completed anchor years. Box = Q1 body (services/yearly_cbdr.py); levels in
box units (0 = low, 1 = high); anchor alive Apr Y → Dec Y+1. Point-in-time: the box is only
used after March closes. Trade: first daily close beyond the level → limit at the level on a
retest within 40 days (gap → fill at the open) → stop ½ box beyond; same-bar stop = loss;
costs 0.03 R. 7 exits × 3 levels × 2 sides = 42 variants, so single cells are not evidence.

## A. How far yearly projections travel (all markets)
| level | reached Apr–Dec of Y | reached by end of Y+1 |
|---|---|---|
| +2 / −1 | 32 % / 22 % | 52 % / 37 % |
| +3 / −2 | 14 % / 8 % | 33 % / 19 % |
| +4 / −3 | 5 % / 3 % | 20 % / 13 % |
| +5 / −4 | 2 % / 1 % | 13 % / 6 % |

"Previous year's dev ended" (reached ±4 inside its own year) is rare: 26 of 348.

**Relay:** after a year that reached +4, the next year's box broke up first 62 % (n 16) vs
57 % for all years. After −3: next year broke down only 30 % (n 10). **No relay effect.**

**Continuation once a level is reached (by end of Y+1)** — the runner odds:
| group | +2→+3 | +3→+4 | +4→+5 | +5→+6 |
|---|---|---|---|---|
| FX + DXY | 63 % (86) | 43 % (54) | 70 % (23) | 50 % (16) |
| gold / silver | 74 % (31) | 78 % (23) | 78 % (18) | 64 % (14) |
| indices + BTC | 62 % (63) | 72 % (39) | 57 % (28) | 44 % (16) |

## B. Break → retest → hold, vs a RANDOM entry with the same stop and exits
| group | best cell | random entry |
|---|---|---|
| FX + DXY | no consistent sign: dev+2 3R +0.22 R, dev+3 −0.14, dev+4 +0.16 (n 22) | +0.03 R |
| gold / silver | long dev+4 hold +2.26 R (n 16), dev+3 hold +1.83 (n 21) | +1.15 R |
| indices | long dev+3 hold +1.06 (n 34); dev+4 −0.32 to +0.49 | +0.54 to +0.74 R |
| BTC | n 3–6 per cell | random hold +14 R |

All-market longs looked good (dev+4 hold PF 2.07) only because gold, indices and BTC rose
for 20 years — random longs do as well. Shorts lose in every group.

## Verdict
- No "relay" edge and no general dev-4 breakout-retest engine. Not built.
- **Gold** is the one place it beats random (≈ +0.7 to +1.1 R per trade with hold), but n = 16–21
  across 42 variants — a lead, not proof. Candidate for the regime-router study, not a trade.
- **Runners:** in gold the next level is reached ~75 % of the time once a level breaks, and
  "hold" beat fixed 3R; in FX "hold" lost and fixed 3R / ladder did better. Hold runners in
  gold, take targets in FX.
