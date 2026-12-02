# Owner's currency-trend rule — test and flag (2 Dec 2026)

**Rule proposed by the owner** after two losses:
- **The losses:** EUR/CHF and CAD/CHF sells were both long CHF, while USD/CHF trended up (CHF weak).
- **The wins:** NZD/USD sell + EUR/NZD buy were both short NZD, while NZD/USD trended down (NZD weak).
- **The rule:** don't post a trade that goes against the **quote currency's** trend vs USD (a retracement trade).

## Checked first
1. **"The CHF crosses move with DXY"**
   - Not now: 60-day correlation with DXY is EUR/CHF 0.05, CAD/CHF 0.04.
   - Over 20 years, trades against the "DXY-implied side" did not do worse: −0.015R vs −0.049R (`scripts/dxy_alignment_check.py`, ~200k trades).
2. **The quote-trend rule itself** (`scripts/leg_trend_check.py`; 15 crosses, 2006–2026, random daily entries, D and W trends, two exit plans):

| | 1 ATR stop / 2R | sniper TP1 → BE → TP2 |
|---|---|---|
| against the quote's trend (D) | **+0.004R** | **−0.019R** |
| not against (D) | −0.051R | −0.053R |
| against the quote's trend (W) | −0.024R | −0.035R |
| not against (W) | −0.039R | −0.046R |
| long the strong currency / short the weak one | −0.081R (worst) | −0.071R (worst) |

On random entries, trades **against** the quote's trend did **better**: crosses mean-revert over 1–10 days. A block would have removed the better trades.

The sniper does not enter at random; it enters at chosen levels. Only its own record can settle the rule. And the rule does separate the owner's four trades: both CHF sells were against, both NZD trades were with.

## Built: flag + forward record (`services/ccy_trend.py`)
- **Every sniper card** shows each currency's daily / weekly trend vs USD. When the trade fights the quote currency's trend it adds **"⚠️ Against the CHF (quote) trend: long CHF while it trends weak"**.
- **The tracker stores the tag.** `/signals` marks flagged trades and shows closed results **with vs against** (W / L / pips).
- **Review at ~30–60 tagged trades.** If "against" clearly loses on our own trades, the flag becomes a filter before the council.
- **Data:** free only (EA bars, then the pool), cached 6 h. Point-in-time: closes before today.
