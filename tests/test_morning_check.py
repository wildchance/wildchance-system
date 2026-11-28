import asyncio
import datetime as dt

from services import cron_schedule as cs, morning_check as mc


def test_text_flags_items_and_lists_bias():
    checks = [(mc.OK, "System", "up"), (mc.BAD, "EA link", "last MT5 bar 300 min ago"), (mc.OK, "AI", "ok")]
    t = mc.text(checks, ["   XAUUSD 3,654.56: BUY (weak) · bounce · medium SELL"],
                ["   🔴 BTCUSD: trend leg in progress (wave 3/C)"], dt.datetime(2026, 11, 30, 6, 15))
    assert "1 item(s) need attention" in t and "❌ EA link" in t and "XAUUSD" in t and "BTCUSD" in t
    assert "All systems go" in mc.text([(mc.OK, "System", "up")], [], [], dt.datetime(2026, 11, 30))


def test_ea_check_weekend_vs_weekday(monkeypatch):
    import services.freshness as fr

    async def stale():
        return {"sources": {"broker_M15": 3000.0}}
    monkeypatch.setattr(fr, "gold_status", stale)
    run = asyncio.new_event_loop().run_until_complete
    assert run(mc._ea(dt.datetime(2026, 11, 29, 12)))[0] == mc.OK          # Sunday: closed is fine
    assert run(mc._ea(dt.datetime(2026, 12, 1, 9)))[0] == mc.BAD           # Tuesday: MT5 is off


def test_checklist_is_scheduled_before_london():
    job = next(j for j in cs.jobs() if j.name == "morning_checklist")
    assert job.tz == "Europe/London" and job.hours == (7,) and job.minute == 15 and job.days == cs.WEEKDAYS
    assert job.calls == (("GET", "/ops/morning?notify=true"),)
