import logging
import time

from googleapiclient.errors import HttpError

from .classifier import ClassificationError, classify
from .cleaner import clean_email
from .config import settings
from .db import SessionLocal, init_db
from .gmail_client import get_message, get_service, list_message_ids
from .labeler import PREFIX, LabelManager
from .repository import labelled_ids, save_log

log = logging.getLogger("labeler.pipeline")


def run_once(dry_run=False, interactive=False):
    """Check the inbox once and process every email that is not handled yet.

    This single function is used by the manual command, the background scheduler
    and (in Week 8) the /sync API endpoint, so the logic exists in one place.
    Returns a dict of counts.
    """
    init_db()
    service = get_service(interactive=interactive)
    labels = LabelManager(service)
    counts = {"labelled": 0, "backfilled": 0, "skipped": 0, "failed": 0}

    with SessionLocal() as session:
        ids = list_message_ids(service, settings.batch_size)
        done = labelled_ids(session, ids)          # one database query for all of them
        counts["skipped"] = len(done)

        for mid in ids:
            if mid in done:
                continue                           # handled before: no Gmail or AI call at all

            m = get_message(service, mid)
            subject = m["subject"][:50]
            base = {"sender": m["from"][:200], "subject": m["subject"][:300]}

            def record(**fields):
                if not dry_run:
                    save_log(session, mid, **base, **fields)

            # Labelled earlier (before the database existed)? Record it, don't re-classify.
            existing = labels.ai_categories(m["label_ids"])
            if existing:
                record(category=existing[0], confidence=None, status="labelled",
                       action_taken="none", source="existing_label", error=None)
                counts["backfilled"] += 1
                log.info("BACKFILL %s%s | %s", PREFIX, existing[0], subject)
                continue

            # New email: clean, classify, label, log.
            body = clean_email(m["plain"], m["html"])
            try:
                category, conf = classify(m["from"], m["subject"], body)
            except ClassificationError as e:
                record(category=None, confidence=None, status="failed",
                       action_taken="none", source="llm", error=str(e)[:300])
                counts["failed"] += 1
                log.warning("NO LABEL (classification failed: %s) | %s", e, subject)
                continue
            except Exception as e:  # network, rate limit, etc.
                record(category=None, confidence=None, status="failed",
                       action_taken="none", source="llm", error=type(e).__name__)
                counts["failed"] += 1
                log.warning("NO LABEL (%s) | %s", type(e).__name__, subject)
                continue

            if dry_run:
                log.info("WOULD APPLY %s%s (%s) | %s", PREFIX, category, conf, subject)
            else:
                try:
                    labels.apply(mid, category)
                except HttpError as e:
                    record(category=category, confidence=conf, status="failed",
                           action_taken="none", source="llm", error=f"Gmail error {e.resp.status}")
                    counts["failed"] += 1
                    log.warning("NO LABEL (Gmail error %s) | %s", e.resp.status, subject)
                    continue
                record(category=category, confidence=conf, status="labelled",
                       action_taken="label_applied", source="llm", error=None)
                log.info("APPLIED %s%s (%s) | %s", PREFIX, category, conf, subject)
            counts["labelled"] += 1
            time.sleep(settings.llm_delay_seconds)

    return counts
