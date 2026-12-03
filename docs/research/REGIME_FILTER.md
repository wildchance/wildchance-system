# Regime filter, gold dev+4 lead, OTE pullbacks (tested 29 Nov 2026)

## 1. Paper engines × regime at entry (PAXG 30-min Aug 2020 → Nov 2026, spot hours)
Regime from gold daily closes strictly before the entry day: vol cone state
(services/vol_regime), OU state (services/ou), trend (close vs SMA20 vs SMA60).
~30 cells tested (3 engines × 10 states) → luck bar for the best t ≈ 2.61.

| engine | cell | before Apr 2025 | after | all | t |
|---|---|---|---|---|---|
| London breakout | vol HIGH | 85 · PF 1.69 | 33 · PF 1.95 | 118 · 60 % · +0.20 % · PF 1.79, every year positive | 2.48 |
| Turtle soup | trend DOWN | 30 · PF 1.81 | 10 · PF 2.93 | 40 · PF 2.10 (2025: 1 trade, −) | 1.76 |
| Weekly swing | — | no state positive in both periods | | | |

Decision: London breakout gets a **shadow record for HIGH-vol entries** (tagged on every
trade, shown in /paper and on the open card) — a lead just under the luck bar, so it is
tracked, not traded. Turtle DOWN: noted, too thin. Weekly swing: no regime rescues it → no
EA port. Gold dev+4 retest (n 16) is too small to split by regime — no test possible yet.

## 2. OTE pullback longs toward the next yearly level (daily, 2000 → 2026)
Setup: price extended ≥ +1.5 above the yearly Q1 box, 40-day high H, leg low L (leg ≥ 1 box);
buy the 0.705 retrace on touch, stop 0.1 leg below L, targets H / next yearly half-step /
hold up to a year. Control: random days with the same extended-leg condition and the same
stop and R-targets.

| group | OTE: next dev | random | OTE: hold | random |
|---|---|---|---|---|
| gold / silver (n 40) | +0.96 R | +0.88 R | +2.52 R | +2.43 R |
| indices (n 50) | +0.19 R | +0.17 R | −0.48 R | +0.35 R |
| BTC (n 27) | −0.43 R | +0.79 R | +2.53 R | +6.72 R |
| FX (n 87) | −0.33 R | +0.02 R | −0.72 R | −0.24 R |

Entry timing at the OTE adds nothing over a random entry; the money in gold came from being
long while gold was extended in its bull market (and hold beat targets). Not built as an
engine. Caution: gold's 2026 box (4,330–5,416) has already traded to −0.83, so the
"gold is always bullish" premise is not the current regime.

## 3. Yearly runner odds — shipped
data/yearly_odds.json (scripts/yearly_odds_build.py): once a projection reached level k,
how often it reached the next half-steps by Dec Y+1, per asset group. Shown in the yearly
CBDR card for the anchors still alive.

---

## Gold forward desk (2 Dec 2026)
`services/gold_forward.py`. Runs at :08 / :38 NY on weekdays (after the paper engine); also `/goldfwd` and `/ops/gold-forward`. Same audit as the COT focus 5:
- **forward record from 2 Dec 2026;**
- **TP cards** to the owner's private chat only;
- **council review** at ≥ 60 graded trades, mean R > 0 and t ≥ 2 per strategy. Shadow until then.

1. **London breakout, HIGH-vol days only.**
   - The paper engine now stores each trade's stop, target and best price (`mfe`), plus the open trades.
   - Forward R = exit vs entry over the entry → stop distance.
   - TP1 = +1R, TP2 = the +2-box target.
2. **Gold yearly dev+3 / dev+4 break → retest → hold** (rule from `docs/research/YEARLY_CBDR_RELAY.md`):
   - entry: the first daily close above the level, then a limit at the level on a retest within 40 days;
   - stop: ½ box below the level;
   - hold: to Dec of the following year, longs only;
   - TP1 / TP2 = the next two levels, as report marks.
   - **Dry run on real prices:** both 2025 setups filled (4,086 / 4,568), ran through both TP levels, then the 2025–26 drop stopped them at −1R. Holding with a fixed stop gives the whole run back on a full reversal. This happened before the forward start, so it is not counted. It is worth weighing when the forward record is reviewed.

### Added to the gold forward desk (2 Dec 2026)
- **3) Turtle soup, trend DOWN only.**
  - The paper `gold_turtle` trades now carry their stop and a `trend` tag: close vs SMA20 vs SMA60, from closes before the entry day.
  - The paper filter accepts `trend` as well as `vol`.
  - Forward R, closed-trade cards.
- **4) Gold / silver 20-day correlation breakdown:** episode watch, graded after 20 sessions. Unconfirmed: per episode it was 36 %, not 74 %.
- **Fed-policy filter** (`services/fed_policy.py`, `/fed`, `/ops/fed-policy`): shown on every FX yearly-zone card.
  - A break against a Fed change of the last 90 days reached the next level 27 % of the time, vs 55 % in calm policy (lead).
  - Today: the 16 Sep hike is active until 15 Dec, so the 9 Dec FOMC matters.

---

## Re-test with the LIVE code, 3 Dec 2026 (`scripts/paper_retest.py`)
Binance 30m, Aug 2020 → 3 Dec 2026. PAXG for gold, BTCUSDT for BTC. The paper engine's own functions and regime tags are used.

| strategy | all | Aug 2020 – Apr 2025 | May 2025 – Nov 2026 |
|---|---|---|---|
| Gold London breakout, all days | 1,170 · 43 % · PF 0.87 | PF 0.76 (t −3.3) | PF 1.16 |
| **London breakout, HIGH-vol only** | **144 · 43 % · PF 1.01** | PF 0.93 | PF 1.05 |
| Gold turtle soup, all | 133 · PF 1.09 | PF 0.91 | PF 1.63 |
| **Turtle soup, trend DOWN only** | **40 · 50 % · PF 2.01** | PF 1.71 | PF 2.63 |
| BTC Monday breakout | 128 · PF 0.83 (−43 %) | PF 0.62 (−87 %) | PF 2.46 (+39 %) |

- **London HIGH-vol: the lead does not reproduce.** The earlier 118 · 60 % · PF 1.79 does not come out of the live code on this data; with the live vol tag it is ≈ break-even. It stays forward-tracked (that record settles it), but it is no longer called a lead. The labels in the cards and `/paper` now say so.
- **Turtle DOWN reproduces** (40 · PF 2.01, both halves positive). Still thin.
- **BTC Monday breakout is not promoted.**
  - It made its money in 2020, 2025 and 2026 (2026 PF 4.25: a BTC down-trend year, all shorts) and lost −94 % over 2021–22.
  - It is added to the gold forward desk as section 5: owner-only "under review" ladders, R grading, and council review at 60 graded trades.
