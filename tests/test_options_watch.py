import datetime as dt

from services import level_radar as lr

TODAY = dt.date(2026, 12, 3)


def _w(key, kind, label, price, status):
    return {"id": f"EUR/USD:wall:{key}", "source": "dealer", "kind": kind, "label": label, "price": price,
            "low": price - 0.0001, "high": price + 0.0001, "status": status}


def _eur(floor_status="tapped", pin_status="fresh", ceil_status="fresh"):
    return [_w("c10", "ceiling", "10Δ call — outer ceiling (08 Dec)", 1.1091, "fresh"),
            _w("c25", "ceiling", "25Δ call — ceiling (08 Dec)", 1.1006, ceil_status),
            _w("pin", "pivot", "pin (ATM, expiry magnet / pain) (08 Dec)", 1.0917, pin_status),
            _w("p25", "floor", "25Δ put — floor (08 Dec)", 1.0824, floor_status),
            _w("p10", "floor", "10Δ put — outer floor (08 Dec)", 1.0724, "fresh")]


def test_first_test_and_break_fire_once_with_the_next_wall():
    lv = _eur()
    prev = {x["id"]: x["status"] for x in lv}
    prev["EUR/USD:wall:p25"] = "fresh"                                   # this hour: first touch of the floor
    ev = lr.options_events(lv, prev, 1.0835, 0.0070, {}, TODAY, 1e9)
    assert len(ev) == 1 and ev[0].startswith("🎯 first test of 25Δ put — floor (08 Dec) 1.08240")
    assert "next floor: 10Δ put — outer floor (08 Dec) 1.07240 (1.6 ATR)" in ev[0]
    lv2 = _eur(floor_status="broken")
    ev2 = lr.options_events(lv2, {x["id"]: x["status"] for x in lv}, 1.0815, 0.0070, {}, TODAY, 1e9 + 3600)
    assert ev2 and ev2[0].startswith("💥 25Δ put — floor (08 Dec) 1.08240 BROKEN — hourly close below")
    again = lr.options_events(lv2, {x["id"]: x["status"] for x in lv2}, 1.0810, 0.0070, {}, TODAY, 1e9 + 7200)
    assert not [e for e in again if "BROKEN" in e]                       # no repeat


def test_pin_magnet_only_near_expiry_and_near_the_pin_once():
    lv, sst = _eur(), {}
    prev = {x["id"]: x["status"] for x in lv}
    assert not lr.options_events(lv, prev, 1.0920, 0.0070, sst, TODAY, 1e9)            # 5 days out
    day = dt.date(2026, 12, 7)
    ev = lr.options_events(lv, prev, 1.0920, 0.0070, sst, day, 1e9)
    assert ev and ev[0].startswith("🧲 pin magnet into the 08 Dec expiry")
    assert not lr.options_events(lv, prev, 1.0921, 0.0070, sst, day, 1e9 + 3600)       # once per expiry
    assert not lr.options_events(lv, prev, 1.0990, 0.0070, {}, day, 1e9)               # 1 ATR away: no


def test_outsized_move_once_a_day_with_position_between_walls():
    lv, sst = _eur(), {}
    prev = {x["id"]: x["status"] for x in lv}
    lr.options_events(lv, prev, 1.0960, 0.0070, sst, TODAY, 1e9)                       # 24 h ago
    ev = lr.options_events(lv, prev, 1.0840, 0.0070, sst, TODAY, 1e9 + 23 * 3600)      # −1.7 ATR
    assert ev and ev[0].startswith("⚡ outsized move: −1.7 ATR in 24 h")
    assert "of the way from 25Δ put — floor (08 Dec) 1.08240 to pin" not in ev[0]        # pin is not a wall
    assert "to 25Δ call — ceiling (08 Dec) 1.10060" in ev[0]
    assert not lr.options_events(lv, prev, 1.0835, 0.0070, sst, TODAY, 1e9 + 24 * 3600)


def test_expiry_parse():
    assert lr.expiry_of("25Δ call — ceiling (08 Dec)", TODAY) == dt.date(2026, 12, 8)
    assert lr.expiry_of("x (09 Jan)", TODAY) == dt.date(2027, 1, 9)
    assert lr.expiry_of("no date", TODAY) is None
