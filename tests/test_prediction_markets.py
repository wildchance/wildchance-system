import datetime as dt
import json

from services import prediction_markets as pm


def _pm(q, yes, d24, vol, end="2026-12-31"):
    return {"id": q[:8], "question": q, "outcomes": json.dumps(["Yes", "No"]), "outcomePrices": json.dumps([str(yes), str(1 - yes)]),
            "oneDayPriceChange": d24, "volume24hr": vol, "endDate": end + "T00:00:00Z"}


def test_themes_map_yes_outcomes_to_assets():
    assert pm.theme_of("Will the Fed increase interest rates by 25 bps after the December 2026 meeting?")[0] == "fed_hike"
    assert pm.theme_of("Will Bitcoin dip to $50,000 by December 31, 2026?")[0] == "btc_down"
    assert pm.theme_of("Will Crude Oil reach a new all-time high by March 31, 2027?")[0] == "oil_up"
    assert pm.theme_of("Will the US tariff rate on Canadian aluminum be >40%?") is None          # too narrow now
    assert pm.theme_of("Xi Jinping out before 2027?") is None


def test_short_dated_price_targets_are_dropped():
    rows = pm.poly_rows([_pm("Will the price of Bitcoin be above $60,000 on December 1?", 0.82, 0.4, 80000, "2026-12-01"),
                         _pm("Will Bitcoin dip to $50,000 by December 31, 2026?", 0.23, -0.06, 1.6e6)], dt.date(2026, 12, 1))
    assert [r["theme"] for r in rows] == ["btc_down"]


def test_kalshi_ladder_to_hike_hold_cut():
    ladder = [{"subtitle": f"{x:.2f}%", "last_price_dollars": p} for x, p in
              ((3.50, "0.99"), (3.75, "0.97"), (4.00, "0.90"), (4.25, "0.05"), (4.50, "0.01"))]
    f = pm.fed_odds(ladder, 4.0)
    assert f == {"hike": 0.9, "hold": 0.07, "cut": 0.03, "upper_now": 4.0}
    assert pm.fed_odds(ladder, 6.0) is None


def test_tilts_follow_the_odds_move_and_spread_usd_to_pairs():
    rows = pm.poly_rows([_pm("Will Bitcoin dip to $50,000 by December 31, 2026?", 0.23, -0.06, 1.6e6),
                         _pm("Will the Fed increase interest rates by 25 bps after the March 2027 meeting?", 0.6, 0.12, 5e5),
                         _pm("Will Bitcoin reach $90,000 by December 31, 2026?", 0.02, -0.001, 1.5e5)])   # < 5 pts: ignored
    t = pm.tilts(rows)
    assert t["BTC/USD"]["tilt"] == 1 and t["BTC/USD"]["n"] == 2       # dip odds ↓ (up, bigger volume) beats Fed hike ↑ (down)
    assert t["EUR/USD"]["tilt"] == -1 and t["USD/JPY"]["tilt"] == 1 and t["XAU/USD"]["tilt"] == -1
    assert pm.align(1, 1) == "aligned" and pm.align(1, -1) == "against" and pm.align(0, 1) == "—"


def test_nearest_meeting_by_close_time_not_ticker():
    jan = [{"event_ticker": "KXFED-27JAN", "close_time": "2027-01-27T18:55:00Z"}]
    apr = [{"event_ticker": "KXFED-27APR", "close_time": "2027-04-28T18:55:00Z"}]
    dec = [{"event_ticker": "KXFED-26DEC", "close_time": "2026-12-09T18:55:00Z"}]
    assert pm.nearest_ladder([apr, jan, dec], "2026-12-02T00:00:00+00:00")[0]["event_ticker"] == "KXFED-26DEC"
    assert pm.nearest_ladder([apr, jan, dec], "2026-12-10T00:00:00+00:00")[0]["event_ticker"] == "KXFED-27JAN"
    assert pm.nearest_ladder([[], dec], "2027-01-01T00:00:00+00:00") == []
