import asyncio
import datetime as dt

from services import cot_history, world_rates as wr

PASTE = """Poland
NBP\tNational Bank of Poland\t3.75%\t3.75%\t0bp\tNov 04, 2026\t1 day
Brazil
BCB\tBanco Central do Brasil\t13.75%\t13.75%\t0bp\tNov 04, 2026\t8 days
United States
FRB\tFederal Reserve\t4.0%\t4.0%\t0bp\tOct 28, 2026\t8 days
Turkey
CBRT\tCentral Bank of the Republic of Turkey\t36.0%\t37.0%\t-100bp\tOct 22, 2026\t9 days
Latvia
ECB\tEuropean Central Bank\t2.65%\t2.65%\t0bp\tOct 29, 2026\t16 days
Germany
ECB\tEuropean Central Bank\t2.65%\t2.65%\t0bp\tOct 29, 2026\t16 days
Argentina
BCRA\tCentral Bank of Argentina\t40.0%\t50.0%\t-1000bp\tMay 15, 2024\t-
India
RBI\tReserve Bank of India\t5.5%\t5.25%\t25bp\tOct 07, 2026\t2 days
"""


def test_parse_collapses_the_euro_members_and_reads_every_field():
    rows = wr.parse(PASTE, "2026-12-01")
    assert [r["country"] for r in rows] == ["Poland", "Brazil", "United States", "Turkey", "Euro Area", "Argentina", "India"]
    tr = rows[3]
    assert tr["rate"] == 36.0 and tr["change_bp"] == -100 and tr["last_meeting"] == "2026-10-22" and tr["next_days"] == 9
    assert rows[5]["next_days"] is None


def test_view_carry_stance_and_next_dates():
    v = wr.view(wr.parse(PASTE, "2026-12-01"), today=dt.date(2026, 12, 1),
                perf={"Brazil": {"m1": 2.0, "m3": 6.5, "y1": 20.0}, "India": {"m1": -1.0, "m3": -2.0, "y1": 5.0}})
    by = {r["country"]: r for r in v["rows"]}
    assert by["Brazil"]["carry_vs_usd"] == 9.75 and by["Brazil"]["tier"] == "EM"
    assert by["Turkey"]["stance"] == "cutting" and by["India"]["stance"] == "hiking"
    assert by["Argentina"]["stance"] == "hold"                         # last move over a year ago
    assert by["Poland"]["next_date"] == "2026-12-02"
    assert [r["country"] for r in v["em_strong"]] == ["Brazil"]           # carry AND rising; India falling
    assert v["upcoming"][0]["country"] == "Poland"


def test_seed_table_loads():
    rows = wr.load_csv()
    assert len(rows) > 90 and any(r["country"] == "Euro Area" for r in rows)
    assert sum(r["country"] == "Euro Area" for r in rows) == 1


def test_returns():
    closes = [100.0] * 200 + [110.0] * 60
    r = wr.returns(closes)
    assert r["m1"] == 0.0 and r["m3"] == 10.0 and r["y1"] == 10.0


def test_import_rejects_a_partial_paste(monkeypatch):
    loop = asyncio.new_event_loop()
    try:
        out = loop.run_until_complete(wr.import_text("Poland\nNBP\tx\t1%\t1%\t0bp\tNov 04, 2026\t1 day"))
    finally:
        loop.close()
    assert not out["ok"]


def test_cot_index_and_board():
    rows = [{"date": f"2026-{i:03d}", "nc_long": 100 + i, "nc_short": 100} for i in range(60)]
    assert cot_history.cot_index(rows, "nc") == 100.0
    assert cot_history.cot_index(rows[:20], "nc") is None                 # too little history
    b = {x["market"]: x for x in cot_history.board()}
    assert set(b) == {"EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD", "XAU", "XAG", "CL"}
    assert all(0 <= x["spec_index"] <= 100 for x in b.values())


def test_rates_page_is_public_and_data_is_private():
    from services import access
    assert "/terminal/rates" in access.PUBLIC_EXACT and "/terminal/rates/data" not in access.PUBLIC_EXACT
