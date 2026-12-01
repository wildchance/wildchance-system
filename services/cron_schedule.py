"""In-app scheduler — the single source of truth for every timed job.

Called by /cron/tick (cron-job.org every 5 min, GitHub Actions hourly as backup).
Each job declares its OWN time zone, so New York / London jobs follow daylight saving
automatically (zoneinfo), and UTC jobs stay fixed. A tick runs every job whose
scheduled time fell inside the look-back window and hasn't run for that slot yet —
slots are claimed in the DB (unique key), so overlapping ticks or restarts never
double-fire, and a missed tick is caught up by the next one.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

from decouple import config

LOOKBACK_MIN = 70           # covers the hourly GitHub backup if cron-job.org is down
WEEKDAYS = (0, 1, 2, 3, 4)  # Mon–Fri (Python weekday())


@dataclass(frozen=True)
class Job:
    name: str
    tz: str                                   # "UTC" | "America/New_York" | "Europe/London"
    hours: Optional[Tuple[int, ...]]          # None = every hour
    minute: int
    calls: Tuple[Tuple[str, str], ...]        # (METHOD, path)
    days: Optional[Tuple[int, ...]] = None    # local weekday filter (Mon=0)
    dom: Optional[int] = None                 # day of month
    months: Optional[Tuple[int, ...]] = None


UTC, NY, LDN = "UTC", "America/New_York", "Europe/London"
P, G = "POST", "GET"


def _acct() -> str:
    return str(config("USDJPY_ACCOUNT_SIZE", default="0") or "0")


def jobs() -> List[Job]:
    """The schedule (ported 1:1 from .github/workflows/scheduled-scans.yml)."""
    hourly = [(P, "/intraday/scan"), (G, "/zconfluence/scan?notify=true"), (P, "/gold/monitor"),
              (P, "/gold/zones/digest?touch_only=true"), (P, "/gold/recon?armed_only=true"),
              (P, "/gold/retracement"), (P, "/gold/confirm?deploy=true"),
              (P, "/gold/levels/refresh?interval=4h"), (P, "/gold/alerter/scan?notify=true"),
              (P, "/sniper/scan?notify=true"), (G, "/fx/rotation?notify=true"),
              (P, "/ops/treasury/check"), (P, "/edge2/ingest")]
    exec_token = config("EXECUTION_TOKEN", default=None)
    if exec_token:
        hourly.insert(1, (G, f"/execution/reconcile?token={exec_token}"))   # GET route
    newday = ((P, "/gold/recon?force=true"), (P, "/gold/retracement?deploy=true"),
              (G, "/swing/scan?notify=true"))
    return [
        # --- session digests + scrapes (UTC) ---
        Job("digest_before_ny", UTC, (5,), 0, ((P, f"/usdjpy/scan?account_size={_acct()}&notify=true"),
            (P, "/wildchance/scrape?tier=6h"), (P, "/alerts/session?label=Before%20New%20York"))),
        Job("digest_ny", UTC, (9,), 0, ((P, "/wildchance/scrape?tier=6h"),
            (P, "/alerts/session?label=New%20York"))),
        Job("digest_after_open", UTC, (17,), 0, ((P, "/wildchance/scrape?tier=6h"),
            (P, "/alerts/session?label=After%20open"))),
        Job("digest_asian_open", UTC, (21,), 0, ((P, "/wildchance/scrape?tier=6h"),
            (P, "/alerts/session?label=Asian%20open"))),
        Job("daily_0600", UTC, (6,), 0, ((P, "/wildchance/scrape?tier=daily"), (G, "/gold/news"),
            (G, "/macro/dashboard?force=true"), (G, "/macro/brief?force=true"),
            (G, "/billing/expire"), (G, "/data/refresh?part=macro"),
            (P, "/gold/dxy/flip"), (P, "/gold/kingdom-report?notify=true"), (P, "/edge2/refresh"))),
        Job("six_hourly", UTC, (0, 12, 18), 0, ((P, "/wildchance/scrape?tier=6h"),
            (P, "/autoalert/confluence?min_confidence=85"), (G, "/sentiment/scan"),
            (G, "/data/refresh?part=sentiment"),
            (G, "/data/options-levels/XAU/USD"), (G, "/data/options-levels/NAS100"),
            (G, "/data/options-levels/US30"),
            (G, "/swing/scan?notify=true"))),
        Job("weekly_cot_fri", UTC, (21,), 0, ((P, "/wildchance/scrape?tier=weekly"),
            (P, "/gold/regime/refresh"), (P, "/gold/dxy/flip")), days=(4,)),
        Job("monthly_scorecard", UTC, (8,), 0, ((P, "/scorecard/digest"),), dom=1),
        Job("hourly", UTC, None, 0, tuple(hourly)),
        # Sunday weekly open — 20:05 New York, once Sunday's CBDR box (17:00 open → 20:00)
        # is complete. 22:00 UTC was 17:00 NY in winter: inside the thin open hour AND the
        # forming box, so the weekly gold swing scan was held every week.
        Job("weekly_review_sun", NY, (20,), 5, ((P, "/scorecard/weekly"),
            (P, "/gold/scan?notify=true"), (P, "/cbdr/alert/XAU/USD?window=trade4"),
            (P, "/gold/monitor"), (P, "/gold/scorecard/digest"), (P, "/gold/stratops/fit"),
            (P, "/yearly/alert")), days=(6,)),
        Job("asia_accumulation", UTC, (2,), 0, ((P, "/gold/intraday?notify=true"),
            (P, "/gold/stratops/deploy")), days=WEEKDAYS),
        Job("crt_asia", UTC, (5,), 0, ((P, "/candlerange/crt?session=asia&execute=true"),), days=WEEKDAYS),
        Job("crt_ny", UTC, (17,), 0, ((P, "/candlerange/crt?session=ny&execute=true"),), days=WEEKDAYS),
        Job("candlerange_0205", UTC, (2,), 5, ((P, "/candlerange/scan"),)),
        Job("candlerange_1405", UTC, (14,), 5, ((P, "/candlerange/scan"),)),
        Job("quarterly_theory", UTC, (7,), 0, ((P, "/quarterly/alert/USD/JPY"),
            (P, "/quarterly/alert/EUR/USD"), (P, "/quarterly/alert/XAU/USD"),
            (P, "/quarterly/alert/NAS100")), dom=1, months=(1, 4, 7, 10)),
        Job("benner_mon", UTC, (8,), 30, ((P, "/benner/alert"),), days=(0,)),
        Job("edgefinder", UTC, (6,), 30, ((P, "/edgefinder/snapshot"), (P, "/edgefinder/digest"))),
        # --- New York / London local time (DST-aware) ---
        Job("prelondon_0300ny", NY, (3,), 0, ((P, "/cbdr/alert/USD/JPY?window=prelondon"),
            (P, "/cbdr/alert/EUR/USD?window=prelondon"), (P, "/cbdr/alert/GBP/USD?window=prelondon"),
            (P, "/cbdr/limits/XAU/USD?window=prelondon&notify=true"),
            (P, "/gold/prelondon?track=true&execute=true"),
            (P, "/gold/zones/digest?touch_only=false"))),
        Job("london_open_0800", LDN, (8,), 0, ((P, "/gold/options/refresh"),
            (P, "/gold/scan?notify=true"),
            (P, "/gold/intraday?notify=true")), days=WEEKDAYS),
        Job("ny_open_0900", NY, (9,), 0, ((P, "/gold/options/refresh"),
            (P, "/gold/scan?notify=true"), (P, "/gold/intraday?notify=true"),
            (P, "/gold/zones/digest?touch_only=false"), (P, "/gold/stratops/deploy")), days=WEEKDAYS),
        Job("ny_am_0930", NY, (9,), 30, ((P, "/gold/intraday?require_distribution=true&notify=true"),),
            days=WEEKDAYS),
        Job("newday_0000ny", NY, (0,), 0, newday),
        # The CBDR box forms 14:00–20:00 NY (entries are held meanwhile); trade it once
        # it is COMPLETE: box levels for the majors + gold, then the swing/recon reads.
        Job("cbdr_complete_2000ny", NY, (20,), 5, (
            (P, "/cbdr/alert/XAU/USD?window=cbdr"), (P, "/cbdr/alert/EUR/USD?window=cbdr"),
            (P, "/cbdr/alert/GBP/USD?window=cbdr"), (P, "/cbdr/alert/USD/JPY?window=cbdr"))
            + newday),
        Job("friday_preclose", NY, (16,), 55, ((P, "/candlerange/friday"),), days=(4,)),
        # Trade journal summaries at the NY close (17:05) — daily on weekdays, weekly Friday
        Job("journal_daily", NY, (17,), 5, ((G, "/journal/report?period=day&notify=true"),), days=WEEKDAYS),
        Job("journal_weekly", NY, (17,), 10, ((G, "/journal/report?period=week&notify=true"),), days=(4,)),
        # CME Daily Bulletin (gold options OI) — prelim after the US close, final next morning
        Job("cme_bulletin", UTC, (1, 14), 40, ((G, "/data/cme/refresh"),), days=WEEKDAYS),
        # weekend: privately remind the owner to upload Friday's bulletin if Render couldn't fetch it
        Job("cme_reminder_weekend", UTC, (9,), 15, ((G, "/data/cme/reminder?notify=true"),), days=(5, 6)),
        # weekly data audit (options screens, CME, retail averages, calendar, feeds) → owner, Saturday
        Job("data_audit_weekly", UTC, (9,), 30, ((G, "/ops/data-audit?notify=true"),), days=(5,)),
        # quiet weekday refresh so the terminal's audit panel reflects weekend CME / vol-screen uploads
        Job("data_audit_refresh", UTC, (6,), 35, ((G, "/ops/data-audit?notify=false"),), days=WEEKDAYS),
        # Signal tracker: every sent card followed to TP / SL, flash card on each TP (every 5 min)
        *[Job(f"signal_track_{m:02d}", UTC, None, m, ((G, "/signals/check"),)) for m in range(0, 60, 5)],
        # Asian box → London trades (sweep-reclaim / breakout with Monday's bias), every 30 min
        Job("asia_london_a", NY, (3, 4, 5, 6, 7, 8, 9, 10, 11), 5, ((G, "/cbdr/session/run?notify=true"),),
            days=WEEKDAYS),
        Job("asia_london_b", NY, (3, 4, 5, 6, 7, 8, 9, 10, 11), 35, ((G, "/cbdr/session/run?notify=true"),),
            days=WEEKDAYS),
        # Weekly walk-forward backtests (Sunday, before the open) → Telegram scorecards
        Job("backtest_weekly", NY, (12,), 10, ((G, "/research/backtest/all?engine=z&notify=true"),
                                              (G, "/research/backtest/all?engine=asia&notify=true")), days=(6,)),
        # Weekly backup of the research tables → owner's Telegram (Sunday)
        Job("backup_weekly", UTC, (3,), 20, ((G, "/ops/backup?send=true"),), days=(6,)),
        # Hardware scout (eBay → landed cost → margin vs local prices) every 6 h
        Job("hardware_scout", UTC, (2, 8, 14, 20), 35, ((G, "/ops/scout"),)),
        # Hardware deal watch (owner's list) every 4 h
        Job("deal_watch", UTC, (1, 5, 9, 13, 17, 21), 25, ((G, "/ops/deals/check"),)),
        # Daily health digest (crashes, failed / slow jobs, failed sends, swallowed errors) → owner
        Job("errors_digest", UTC, (5,), 50, ((G, "/ops/errors/digest?notify=true"),)),
        # routine morning checklist, before the London open (07:15 London time, DST-aware)
        Job("morning_checklist", LDN, (7,), 15, ((G, "/ops/morning?notify=true"),), days=WEEKDAYS),
        # drift watch before the checklist (alerts only on NEW drift); labels after the NY close
        Job("drift_watch", UTC, (6,), 45, ((G, "/ops/drift?notify=true"),), days=WEEKDAYS),
        # Agency desk: AI analysts file their views (shadow seat) before London, NY and the Asia open
        Job("agency_desk", UTC, (6, 12, 21), 20, ((G, "/ops/agency?run=true"),)),
        Job("rr_weekly", NY, (12,), 25, ((G, "/ops/rr?notify=true"),), days=(6,)),   # Sunday, after the backtests
        Job("zone_watch", UTC, None, 7, ((G, "/ops/zones?notify=true"),)),            # hourly: yearly zones tapped?
        Job("level_radar", UTC, None, 12, ((G, "/ops/radar?notify=true"),)),          # hourly: fresh levels, wall updates
        *[Job(f"signal_audit_{m:02d}", UTC, None, m, ((G, "/ops/signal-audit?notify=true"),)) for m in (9, 24, 39, 54)],
        Job("cot_focus", UTC, (1, 5, 9, 13, 17, 21), 41, ((G, "/ops/cot-focus?notify=true"),), days=(0, 1, 2, 3, 4)),
        Job("prediction_markets", UTC, tuple(range(0, 24, 2)), 17, ((G, "/ops/prediction-markets?notify=true"),)),
        Job("fomc_brief", UTC, (6,), 35, ((G, "/ops/fomc-brief?notify=true"),), days=(0, 1, 2, 3, 4)),   # decision mornings
        Job("cot_watch", UTC, (1,), 15, ((G, "/ops/cot-watch?notify=true"),), days=(5,)),   # Sat 01:15 UTC, after the Fri COT release
        Job("ea_watchdog", UTC, None, 3, ((G, "/ops/ea-watchdog?notify=true"),)),       # MT5 silent? (power cut, PC asleep)
        Job("ea_watchdog_half", UTC, None, 33, ((G, "/ops/ea-watchdog?notify=true"),)),
        Job("pairs_scan", UTC, (7,), 5, ((G, "/ops/pairs?notify=true"),), days=WEEKDAYS),
        # gold weekly swing (paper): every completed 30-min bar, Monday map → Friday close
        Job("gold_weekly_a", NY, None, 2, ((G, "/ops/goldweekly"),), days=WEEKDAYS),
        Job("gold_weekly_b", NY, None, 32, ((G, "/ops/goldweekly"),), days=WEEKDAYS),
        Job("paper_strats_a", NY, None, 4, ((G, "/ops/paper"),), days=WEEKDAYS),
        Job("paper_strats_b", NY, None, 34, ((G, "/ops/paper"),), days=WEEKDAYS),
        Job("gold_forward_a", NY, None, 8, ((G, "/ops/gold-forward?notify=true"),), days=WEEKDAYS),   # after paper
        Job("gold_forward_b", NY, None, 38, ((G, "/ops/gold-forward?notify=true"),), days=WEEKDAYS),
        Job("triple_barrier_labels", NY, (17,), 20, ((G, "/ops/labels?run=true"),), days=WEEKDAYS),
        # Currency strength matrix + today's rotation, before London
        Job("fx_strength_morning", UTC, (6,), 40, ((G, "/fx/strength?notify=true"),), days=WEEKDAYS),
        # Economic calendar — refresh 4×/day, learn each release's move nightly, week card Sunday
        Job("calendar_refresh", UTC, (0, 6, 12, 18), 15, ((G, "/data/calendar/refresh"),)),
        Job("calendar_learn", UTC, (23,), 20, ((G, "/data/calendar/learn"),), days=WEEKDAYS),
        Job("calendar_week_sun", NY, (17,), 30, ((G, "/data/calendar/refresh"), (G, "/data/calendar/week?notify=true")),
            days=(6,)),
        # Sweeper drones — whole universe, 3×/day ahead of Asia, London and New York
        Job("sweeper_drones", UTC, (1, 9, 15), 30, ((P, "/sweep/run?notify=true"),), days=WEEKDAYS),
        # Monday's CBDR closes 20:00 NY → the week's map (SD ladder + COT direction)
        Job("weekly_map_mon", NY, (20,), 10, tuple((G, f"/cbdr/week/{p}?notify=true") for p in (
            "EUR/USD", "GBP/USD", "USD/JPY", "USD/CHF", "USD/CAD", "AUD/USD", "XAU/USD")), days=(0,)),
    ]


def slots(job: Job, now: dt.datetime, lookback_min: int = LOOKBACK_MIN) -> List[dt.datetime]:
    """Scheduled UTC instants of ``job`` inside (now − lookback, now]."""
    tz = ZoneInfo(job.tz)
    start = now - dt.timedelta(minutes=lookback_min)
    out = []
    local_now = now.astimezone(tz)
    for day_off in (-1, 0):
        d = (local_now + dt.timedelta(days=day_off)).date()
        if job.days is not None and d.weekday() not in job.days:
            continue
        if job.dom is not None and d.day != job.dom:
            continue
        if job.months is not None and d.month not in job.months:
            continue
        for h in (job.hours if job.hours is not None else range(24)):
            local = dt.datetime(d.year, d.month, d.day, h, job.minute, tzinfo=tz)
            u = local.astimezone(dt.timezone.utc)
            if start < u <= now:
                out.append(u)
    return out


def due(now: dt.datetime, done: Iterable[str] = (), job_list: Optional[Sequence[Job]] = None,
        lookback_min: int = LOOKBACK_MIN) -> List[Tuple[str, Job]]:
    """[(slot_key, job)] due at ``now`` and not yet in ``done``."""
    done = set(done)
    res = []
    for j in job_list or jobs():
        for s in slots(j, now, lookback_min):
            key = f"{j.name}@{s:%Y-%m-%dT%H:%MZ}"
            if key not in done:
                res.append((key, j))
    return res


# Call classes for the central trade gate (services.trade_gate.session_block):
#   ENTRY  → new trades / deploys / trade alerts: held on weekends AND while the CBDR box forms
#   DIGEST → setup / breach / box digests: held on weekends only (Friday's bars)
#   other  → manage open trades, scrapes, COT, refreshes, reports: always run
import re as _re

_ENTRY = _re.compile(r"execute=true|deploy=true|/stratops/deploy|/gold/scan|/gold/intraday|"
                     r"/gold/alerter|/swing/scan|/zconfluence|/cbdr/limits|/gold/prelondon|"
                     r"/gold/recon|/candlerange/crt|/autoalert|/sniper/scan")
_DIGEST = _re.compile(r"/alerts/session|/intraday/scan|/cbdr/alert|/candlerange/(scan|friday)|"
                      r"/gold/zones/digest|/gold/kingdom-report|/gold/dxy/flip|/usdjpy/scan|/yearly/alert|/cbdr/week|"
                      r"/sweep/run")


def call_class(path: str) -> str:
    if _ENTRY.search(path):
        return "entry"
    if _DIGEST.search(path):
        return "digest"
    return "other"


def hold_reason(path: str, now: dt.datetime) -> Optional[str]:
    """Why the central gate holds this call right now (None = run it)."""
    from services.freshness import market_open
    from services.trade_gate import session_block
    cls = call_class(path)
    if cls == "other":
        return None
    if not market_open(now):
        return "market closed"
    if cls == "entry":
        return session_block(now)
    return None


def redact(path: str) -> str:
    import re
    return re.sub(r"(token=)[^&]+", r"\1***", path)
