import datetime as dt

from services import ccy_trend as ct, signal_tracker as st


def _series(start, step, n=320):
    d0 = dt.date(2025, 9, 1)
    return [(d0 + dt.timedelta(days=i), start + step * i) for i in range(n)]


def test_currency_trend_vs_usd_with_inversion():
    up = _series(1.0, 0.001)
    assert ct.ccy_trends(up, False, dt.date(2027, 1, 1)) == {"D": 1, "W": 1}
    assert ct.ccy_trends(up, True, dt.date(2027, 1, 1)) == {"D": -1, "W": -1}      # USD/CHF up = CHF weak


def test_owner_cases_chf_against_nzd_with():
    tr = {"CHF": {"D": -1, "W": -1}, "EUR": {"D": -1, "W": 0}, "CAD": {"D": 0, "W": 0},
          "NZD": {"D": -1, "W": -1}, "USD": {"D": 1, "W": 1}}
    chf = ct.tag("CAD/CHF", "SELL", tr)                 # long CHF while CHF trends weak
    assert chf["long"] == "CHF" and chf["against_quote"] and chf["against_any"]
    assert "long CHF while it trends weak" in chf["line"]
    eurnzd = ct.tag("EUR/NZD", "BUY", tr)               # the owner's winner: short NZD (quote) while NZD is weak
    assert not eurnzd["against_quote"] and "⚠️" not in eurnzd["line"]
    nzd = ct.tag("NZD/USD", "SELL", tr)                 # short NZD (weak), long USD (strong)
    assert nzd["short"] == "NZD" and not nzd["against_quote"] and "⚠️" not in nzd["line"]
    assert ct.tag("XAU/USD", "BUY", tr) is None


def test_tracker_counts_with_vs_against():
    a = st.new_signal("CAD/CHF", "SELL", 0.58868, 0.5909, [0.58646], "sniper", ts=0)
    a.update(result="loss", pips=-22.2, ccy_trend={"against_quote": True})
    b = st.new_signal("NZD/USD", "SELL", 0.54552, 0.54784, [0.54321], "sniper", ts=0)
    b.update(result="win", pips=23.1, ccy_trend={"against_quote": False})
    s = st.summarise([a, b])["ccy_trend"]
    assert s == {"with": {"win": 1, "loss": 0, "pips": 23.1}, "against": {"win": 0, "loss": 1, "pips": -22.2}}
    assert "Currency-trend flag" in st.review_text([a, b], 14, now=1)
