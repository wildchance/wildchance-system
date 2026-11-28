from services import council, orderflow_l3 as of


def _book(now=1000.0):
    b = of.Book()
    bids = [["100.0", "1.0", "b1"], ["99.9", "40.0", "b2"], ["99.5", "1.0", "b3"], ["99.0", "1.0", "b4"]]
    asks = [["100.1", "1.0", "a1"], ["100.5", "1.0", "a2"], ["101.0", "1.0", "a3"]]
    of_bucket, of_band = of.BUCKET, of.WALL_BAND_PCT
    return b, bids, asks


def test_walls_need_age_and_size(monkeypatch):
    monkeypatch.setattr(of, "BUCKET", 0.1)
    b, bids, asks = _book()
    b.snapshot(bids, asks, now=1000.0)                       # snapshot orders count as aged
    w = b.walls(now=1000.0)
    assert w["bids"] and w["bids"][0]["price"] == 99.9 and w["bids"][0]["btc"] == 40.0
    b.on("order_created", {"id": "x", "order_type": 1, "price": 100.3, "amount": 50}, now=1001.0)
    assert all(x["price"] != 100.3 for x in b.walls(now=1001.0)["asks"])      # too fresh to trust
    assert any(x["price"] == 100.3 for x in b.walls(now=1001.0 + of.MIN_AGE_S)["asks"])


def test_spoof_detection_only_for_big_seen_unfilled_orders():
    b, bids, asks = _book()
    b.snapshot(bids, asks, now=1000.0)
    b.on("order_created", {"id": "s", "order_type": 0, "price": 99.95, "amount": 25}, now=1000.0)
    b.on("order_deleted", {"id": "s"}, now=1005.0)            # sat 5 s, never filled → spoof
    b.on("order_created", {"id": "q", "order_type": 0, "price": 99.95, "amount": 25}, now=1006.0)
    b.on("order_deleted", {"id": "q"}, now=1006.5)            # 0.5 s re-quote → not counted
    b.on("order_created", {"id": "f", "order_type": 0, "price": 99.95, "amount": 25}, now=1007.0)
    b.on("order_changed", {"id": "f", "price": 99.95, "amount": 20, "amount_traded": "5"}, now=1008.0)
    b.on("order_deleted", {"id": "f"}, now=1009.0)            # partly filled → genuine
    r = b.read(now=1010.0)
    assert r["spoof_bids_btc"] == 25 and r["spoof_asks_btc"] == 0


def test_aggression_scales_with_tape_and_votes():
    b, bids, asks = _book()
    b.snapshot(bids, asks, now=1000.0)
    b.on("trade", {"price": 100.1, "amount": 0.01, "type": 0}, now=1001.0)
    assert abs(b.read(now=1002.0)["aggression"]) < 0.01                   # thin tape = no read
    for i in range(30):
        b.on("trade", {"price": 100.1, "amount": 0.5, "type": 0}, now=1002.0 + i)
    r = b.read(now=1040.0)
    assert r["aggression"] > 0.9 and r["score"] > 0
    assert council.vote_orderflow({**r, "score": 0.6}, "BUY")["vote"] == 1
    assert council.vote_orderflow({**r, "score": 0.6}, "SELL")["vote"] == -1
    assert council.vote_orderflow({**r, "score": 0.1}, "BUY")["vote"] == 0
    assert council.vote_orderflow({**r, "stale": True, "score": 0.9}, "BUY")["vote"] == 0


def test_text_renders():
    b, bids, asks = _book()
    b.snapshot(bids, asks, now=1000.0)
    t = of.text({**b.read(now=1000.0), "stream": "live"})
    assert "Level-3" in t and "Bid walls" in t
