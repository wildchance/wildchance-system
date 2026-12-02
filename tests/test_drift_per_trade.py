from services import case_library as cl, drift


def _case(cid, role, outcome, votes, t):
    return {"source": "live", "case_id": cid, "role": role, "outcome": outcome, "votes": votes, "t": t}


def test_one_vote_per_trade_not_per_role():
    v = {"weekly": 1, "history": 1}
    rows = [_case(1, r, "broke", v, 100) for r in ("range low", "extreme 2", "TP3", "bear mean", "central limit", "bull mean", "equilibrium")]
    rows += [_case(2, r, "broke", v, 200) for r in ("range high", "extreme 1", "TP1", "buy/sell limit", "bear mean", "bull mean", "range low", "x")]
    one = cl.per_trade(rows)
    assert [c["case_id"] for c in one] == [1, 2]                    # 15 role rows → 2 trades
    assert len(drift.agent_votes(one)["weekly"]) == 2
    assert len(drift.agent_votes(rows)["weekly"]) == 15             # the old inflated count
    assert cl.per_trade([{"source": "csv", "case_id": 9}]) == []    # research rows are not live trades
