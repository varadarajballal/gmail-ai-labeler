import sys
import time

from googleapiclient.errors import HttpError

from app.classifier import ClassificationError, classify
from app.cleaner import clean_email
from app.config import settings
from app.db import SessionLocal, init_db
from app.gmail_client import get_message, get_service, list_message_ids
from app.labeler import PREFIX, LabelManager
from app.repository import get_log, save_log


def main():
    dry_run = "--dry-run" in sys.argv
    print("DRY RUN: nothing is changed in Gmail or the database\n" if dry_run
          else "LIVE RUN: labels are applied and every email is logged\n")

    init_db()
    service = get_service()
    labels = LabelManager(service)
    counts = {"labelled": 0, "backfilled": 0, "skipped": 0, "failed": 0}

    with SessionLocal() as session:
        for i, mid in enumerate(list_message_ids(service, settings.batch_size), 1):
            m = get_message(service, mid)
            subject = m["subject"][:50]
            base = {"sender": m["from"][:200], "subject": m["subject"][:300]}

            def log(**fields):
                if not dry_run:
                    save_log(session, mid, **base, **fields)

            # 1. Already handled successfully? The database remembers.
            row = get_log(session, mid)
            if row and row.status == "labelled":
                counts["skipped"] += 1
                print(f"{i:2}. SKIP (already in database: {row.category}) | {subject}")
                continue

            # 2. Labelled earlier (Week 3, before the database existed)? Record it, don't re-classify.
            existing = labels.ai_categories(m["label_ids"])
            if existing:
                log(category=existing[0], confidence=None, status="labelled",
                    action_taken="none", source="existing_label", error=None)
                counts["backfilled"] += 1
                print(f"{i:2}. BACKFILL {PREFIX}{existing[0]} (label already on email) | {subject}")
                continue

            # 3. New email: clean, classify, label, log.
            body = clean_email(m["plain"], m["html"])
            try:
                category, conf = classify(m["from"], m["subject"], body)
            except ClassificationError as e:
                log(category=None, confidence=None, status="failed",
                    action_taken="none", source="llm", error=str(e)[:300])
                counts["failed"] += 1
                print(f"{i:2}. NO LABEL (classification failed: {e}) | {subject}")
                continue
            except Exception as e:  # network, rate limit, etc.
                log(category=None, confidence=None, status="failed",
                    action_taken="none", source="llm", error=type(e).__name__)
                counts["failed"] += 1
                print(f"{i:2}. NO LABEL ({type(e).__name__}) | {subject}")
                continue

            if dry_run:
                print(f"{i:2}. WOULD APPLY {PREFIX}{category} ({conf}) | {subject}")
            else:
                try:
                    labels.apply(mid, category)
                except HttpError as e:
                    log(category=category, confidence=conf, status="failed",
                        action_taken="none", source="llm", error=f"Gmail error {e.resp.status}")
                    counts["failed"] += 1
                    print(f"{i:2}. NO LABEL (Gmail error {e.resp.status}) | {subject}")
                    continue
                log(category=category, confidence=conf, status="labelled",
                    action_taken="label_applied", source="llm", error=None)
                print(f"{i:2}. APPLIED {PREFIX}{category} ({conf}) | {subject}")
            counts["labelled"] += 1
            time.sleep(settings.llm_delay_seconds)

    verb = "would be labelled" if dry_run else "newly labelled"
    print(f"\nDone: {counts['labelled']} {verb}, {counts['backfilled']} backfilled, "
          f"{counts['skipped']} skipped, {counts['failed']} failed")


if __name__ == "__main__":
    main()
