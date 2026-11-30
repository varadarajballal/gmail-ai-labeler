import logging
import threading
import time
from datetime import timedelta

from .actions import plan_actions
from .classifier import classify
from .cleaner import clean_email
from .config import settings
from .db import SessionLocal, init_db
from .gmail_client import get_message, get_service, list_message_ids
from .labeler import PREFIX, LabelManager
from .repository import (blocked_retry_ids, due_retry_ids, get_retry, labelled_ids,
                         mark_retry_done, save_log, schedule_retry)
from .retry import classify_error, utcnow

log = logging.getLogger("labeler.pipeline")

_clock = utcnow        # tests replace this with a fake clock
_pause_until = None    # set when a service tells us to slow down (HTTP 429)
_run_lock = threading.Lock()   # only one run at a time: scheduler poll vs /sync endpoint


def _new_counts():
    return {"labelled": 0, "retried": 0, "backfilled": 0, "skipped": 0,
            "busy": False, "failed": 0, "dead": 0, "review": 0, "starred": 0, "archived": 0,
            "paused": False, "fatal": False}


def run_once(dry_run=False, interactive=False):
    """Run one pass, unless another pass (scheduler poll or /sync call) is already running.

    Two passes at once would label the same email twice and call the AI twice, so the second one
    returns immediately with counts["busy"] = True and does nothing."""
    if not _run_lock.acquire(blocking=False):
        counts = _new_counts()
        counts["busy"] = True
        log.info("Another run is already in progress - skipping this one")
        return counts
    try:
        return _run_once(dry_run=dry_run, interactive=interactive)
    finally:
        _run_lock.release()


def _run_once(dry_run=False, interactive=False):
    """Check the inbox once and process every email that is not handled yet.

    Used by the manual command, the background scheduler and (Week 8) the /sync endpoint.

    Failure rules (the core of Week 6):
      * a failure NEVER results in a label
      * temporary failures go to the retry queue and are retried with exponential backoff
      * a rate limit (429) pauses the whole poll; untouched emails simply wait
      * after retry_max_attempts the email is marked 'dead' and left alone
      * a configuration problem (bad key, no permission) stops the poll and is logged loudly
    """
    global _pause_until
    counts = _new_counts()

    if _pause_until and _clock() < _pause_until:
        counts["paused"] = True
        log.info("Rate-limit pause active until %s UTC - skipping this poll",
                 _pause_until.strftime("%H:%M:%S"))
        return counts

    init_db()
    service = get_service(interactive=interactive)
    labels = LabelManager(service)

    with SessionLocal() as session:
        now = _clock()
        ids = list_message_ids(service, settings.batch_size)
        done = labelled_ids(session, ids)
        blocked = blocked_retry_ids(session, ids, now)   # waiting for backoff, or dead
        due = due_retry_ids(session, now)                # ready to retry now (any age)
        due_set = set(due)
        counts["skipped"] = len(done)
        work = due + [i for i in ids if i not in done and i not in blocked and i not in due_set]

        for mid in work:
            pending = get_retry(session, mid)
            is_retry = pending is not None and pending.status == "pending"
            base, subject = {}, mid
            category = conf = None
            try:
                m = get_message(service, mid)
                subject = m["subject"][:50]
                base = {"sender": m["from"][:200], "subject": m["subject"][:300]}

                existing = labels.ai_categories(m["label_ids"])
                if existing:   # already labelled in Gmail (e.g. before the database existed)
                    if not dry_run:
                        save_log(session, mid, **base, category=existing[0], confidence=None,
                                 status="labelled", action_taken="none",
                                 source="existing_label", error=None)
                        if is_retry:
                            mark_retry_done(session, mid, _clock())
                    counts["backfilled"] += 1
                    log.info("BACKFILL %s%s | %s", PREFIX, existing[0], subject)
                    continue

                called_ai = False
                if is_retry and pending.category:
                    category, conf = pending.category, pending.confidence   # AI already answered
                else:
                    body = clean_email(m["plain"], m["html"])
                    category, conf = classify(m["from"], m["subject"], body)
                    called_ai = True

                plan = plan_actions(
                    category, conf,
                    threshold=settings.confidence_threshold,
                    enable_star=settings.enable_star,
                    enable_archive=settings.enable_archive,
                    star_categories=settings.star_set,
                    archive_categories=settings.archive_set,
                    archive_min_confidence=settings.archive_min_confidence,
                )
                extras = (" +star" if plan.star else "") + (" +archive" if plan.archive else "")
                if dry_run:
                    log.info("WOULD APPLY %s%s%s (AI said %s, %s) | %s", PREFIX, plan.label_category,
                             extras, category, conf, subject)
                else:
                    labels.apply(mid, plan.label_category, star=plan.star, archive=plan.archive)
                    save_log(session, mid, **base, category=category, confidence=conf,
                             status=plan.status, action_taken=plan.action,
                             source="llm", error=None)
                    if is_retry:
                        mark_retry_done(session, mid, _clock())
                        counts["retried"] += 1
                    if plan.status == "needs_review":
                        log.warning("LOW CONFIDENCE %s (AI said %s) -> %s%s | %s", conf, category,
                                    PREFIX, plan.label_category, subject)
                    else:
                        log.info("APPLIED %s%s (%s)%s%s | %s", PREFIX, category, conf, extras,
                                 f" after {pending.attempts} failed attempt(s)" if is_retry else "",
                                 subject)
                if plan.status == "needs_review":
                    counts["review"] += 1
                else:
                    counts["labelled"] += 1
                counts["starred"] += plan.star
                counts["archived"] += plan.archive
                if called_ai:
                    time.sleep(settings.llm_delay_seconds)

            except Exception as e:
                kind, retry_after = classify_error(e)
                err = f"{type(e).__name__}: {e}"[:300]

                if kind == "rate_limit":
                    wait = min(retry_after or settings.rate_limit_pause_seconds,
                               settings.retry_max_delay_seconds)
                    if not dry_run:
                        _pause_until = _clock() + timedelta(seconds=wait)
                    counts["paused"] = True
                    log.warning("RATE LIMITED (%s). Pausing %.0f s; remaining emails stay untouched.",
                                type(e).__name__, wait)
                    break

                if kind == "fatal":
                    counts["fatal"] = True
                    log.error("FATAL: %s - fix the cause. Nothing was labelled for this email.", err)
                    break

                counts["failed"] += 1
                if dry_run:
                    log.warning("WOULD FAIL (%s) | %s", err, subject)
                    continue
                row = schedule_retry(
                    session, mid, err, _clock(),
                    base_seconds=settings.retry_base_seconds,
                    max_attempts=settings.retry_max_attempts,
                    max_delay=settings.retry_max_delay_seconds,
                    permanent=(kind == "permanent"),
                    category=category, confidence=conf,
                )
                save_log(session, mid, **base, category=None, confidence=None, status="failed",
                         action_taken="none", source="llm", error=err)
                if row.status == "dead":
                    counts["dead"] += 1
                    log.error("GAVE UP after %d attempt(s): %s | %s", row.attempts, err, subject)
                else:
                    log.warning("NO LABEL (%s). Attempt %d, retry at %s UTC | %s", err, row.attempts,
                                row.next_retry_at.strftime("%H:%M:%S"), subject)

    return counts
