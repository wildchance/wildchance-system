# Prediction markets as sentiment (Dec 2026)

`services/prediction_markets.py`. Runs every 2 h (:17 UTC); also `/odds`, `/ops/prediction-markets` and the VIP desk.

**Sources:** public, no keys.
- **Kalshi:** the Fed rate ladder of the next meeting ("upper bound above X % after the meeting" → hike / hold / cut vs today's rate).
- **Polymarket:** the ~500 busiest open markets.

**Relevance**
- **Themes:** Fed hike / cut / hold, recession, inflation; BTC, gold, oil and S&P price targets; shutdown / US default as risk-off.
- **Excluded:**
  - price targets that settle within 7 days (they just track spot);
  - narrow tariff markets.

**Tilt**
- A market's YES outcome maps to our assets; e.g. "Fed hikes" → USD ↑, which is spread onto the USD pairs, plus gold ↓, S&P ↓, BTC ↓.
- When its odds move ≥ 5 pts in 24 h, that tilts those assets (weighted by √ of 24 h volume), summed per asset.
- Each asset's tilt is compared with the system's Elliott W1 + D1 bias → **aligned / against**.

**First live read (1 Dec 2026)**
- Kalshi: a 9 Dec hike ≈ 98 %.
- Polymarket: "Fed +25 bp" 95.5 %. BTC year-end dip odds falling (−6 pts at $50k, −13 pts at $55k) → a BTC up-tilt.

**Status: information only.** It is not a council vote and never a trade.
- Big moves (≥ 10 pts on ≥ $50k 24 h volume) and Fed-odds shifts (≥ 10 pts) are sent to the owner once.
- **One snapshot a day is stored** (`pm_history`), so the pre-registered test can be run once ~6 months of history exists: do odds shifts lead the mapped asset's next 1–5-day move, beyond what price already did?
