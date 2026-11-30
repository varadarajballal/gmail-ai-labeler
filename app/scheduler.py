import logging
from datetime import datetime, timezone

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.schedulers.blocking import BlockingScheduler

from .config import settings
from .gmail_client import AuthRequired
from .pipeline import run_once

log = logging.getLogger("labeler.scheduler")


def poll_job():
    """One scheduled check. It must NEVER raise: one bad poll must not stop the scheduler."""
    try:
        c = run_once(dry_run=False, interactive=False)
        if c["busy"]:
            log.info("poll skipped: another run is in progress")
        elif c["paused"] and not (c["labelled"] or c["failed"] or c["review"]):
            log.info("poll skipped: rate-limit pause is active")
        else:
            log.info("poll done: %d labelled (%d were retries), %d need review, %d starred, "
                     "%d archived, %d backfilled, %d already done, %d failed (%d given up)%s",
                     c["labelled"], c["retried"], c["review"], c["starred"], c["archived"],
                     c["backfilled"], c["skipped"], c["failed"], c["dead"],
                     "  [stopped early: rate limit]" if c["paused"] else "")
        if c["fatal"]:
            log.error("A fatal error stopped this poll - see the FATAL line above")
    except AuthRequired as e:
        log.error("GMAIL LOGIN EXPIRED - nothing is being labelled. %s", e)
    except Exception:
        log.exception("poll failed (will try again at the next interval)")


def create_scheduler(blocking=True):
    """blocking=True: for run_scheduler.py (keeps the program alive).
    blocking=False: for Week 8, so the scheduler can live inside the FastAPI app."""
    scheduler = BlockingScheduler() if blocking else BackgroundScheduler()
    scheduler.add_job(
        poll_job,
        "interval",
        minutes=settings.poll_interval_minutes,
        id="poll",
        max_instances=1,   # never run two polls at the same time
        coalesce=True,     # if the PC slept and polls were missed, run once, not many times
        next_run_time=datetime.now(timezone.utc),  # first poll immediately
    )
    return scheduler
