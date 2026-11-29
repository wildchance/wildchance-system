# BTMM v2.2 (the EA's dashboard logic) — replay backtest (29 Nov 2026)

**Why:** the on-chart "STATS M/W" panel (e.g. BTC H8 11 trades +3.00R, H3 10 trades +2.33R) counts
a few weeks of visible chart. To know whether the EA's logic works, it was ported 1:1 to Python
(`backtest/btmm.py`, tests in `tests/test_btmm_replay.py`) and replayed on years of bars.

**Data:** Binance BTCUSDT 30-min Aug 2020 → Nov 2026; PAXG (gold) 30-min Aug 2020 → Nov 2026 on
spot hours only; aggregated to H1 / H3 / H6 / H8 (UTC). EA defaults: EMA 13/50/200/800 levels,
M/W at HOD/LOD/PDH/PDL with quality ≥ 6, ID50, chop (ADX < 20 or EMA13–800 < 1.2 ATR), London/NY
only, ADR ≤ 80 %, sweep-or-location, ID50 session-bias, SL ≤ 4 ATR, lunar direction; SL pattern
extreme + 0.3 ATR (≥ 1 ATR); TP 1R / 1.8R / 3R thirds, BE after TP1; 300-bar time exit;
0.03 R costs. Not replayed: the app/council gate, news windows, spread, cluster limit.

| market | TF | trades | win | avg R | PF | total | t |
|---|---|---|---|---|---|---|---|
| BTC | H1 | 185 | 46 % | −0.13 | 0.77 | −24.0 R (DD 32.9) | −1.6 |
| BTC | H3 | 47 | 47 % | −0.03 | 0.95 | −1.3 R | |
| BTC | H6 | 21 | 48 % | +0.20 | 1.36 | +4.1 R | 0.7 |
| BTC | H8 | 22 | 50 % | +0.17 | 1.34 | +3.8 R | 0.6 |
| gold | H1 | 63 | 57 % | +0.15 | 1.33 | +9.3 R (DD 6.2) | 1.0 |
| gold | H3 | 16 | 38 % | −0.39 | 0.39 | −6.3 R | |
| gold | H6 | 15 | 47 % | +0.02 | 1.03 | +0.3 R | |
| gold | H8 | 6 | 50 % | +0.44 | 1.85 | +2.6 R | |

BTC H1 by year: 2021 −9.9 R · 2022 −7.9 · 2023 −4.9 · 2024 −0.1 · 2025 +7.6 · 2026 −8.6.
Gold H1 by year: positive 2021, 2023, 2024, 2025; negative 2020, 2022, 2026.

**What stops setups (H1):** chop filter first by far (BTC 1,057 / gold 826 setups), then
session, ADR, lunar; ~200 BTC / ~66 gold setups survive to a trade.

| variant (H1) | BTC | gold |
|---|---|---|
| EA defaults | 185 · −0.13 R | 63 · +0.15 R |
| lunar off | 313 · −0.09 R | 127 · +0.02 R |
| lunar off, no ADR cap | 457 · −0.11 R | 262 · −0.16 R |
| lunar off, any session | 560 · −0.03 R | 270 · −0.09 R |

The ADR cap and session filter help (removing them is worse). Lunar helps gold and hurts BTC
— it halves the trades either way, consistent with a coin-flip filter.

## Verdict
- **No proven edge.** No cell beats luck (best t ≈ 1.0); BTC H1 leans negative.
- The dashboard's M/W stats are a few weeks of chart — not evidence.
- **BTC with the BTMM EA: don't trade it live** on these settings; H6/H8 look positive but are
  ~3 trades a year (21–22 trades in six years).
- **Gold H1** is the only acceptable-looking cell (+0.15 R, DD 6 R, PF 1.33, 4 of 7 years up) —
  keep it at minimum size behind the council gate until the live record says more.
- The council/app gate (not replayable here) is the other filter; the live setup log
  (`/bridge/setup` + triple-barrier labels) is what will show whether it adds the missing edge.
