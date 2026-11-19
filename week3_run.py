import sys
import time

from googleapiclient.errors import HttpError

from app.classifier import ClassificationError, classify
from app.cleaner import clean_email
from app.gmail_client import get_message, get_service, list_message_ids
from app.labeler import PREFIX, LabelManager

LIMIT = 20


def main():
    dry_run = "--dry-run" in sys.argv
    print("DRY RUN: nothing will be changed in Gmail\n" if dry_run else "LIVE RUN: labels will be applied\n")

    service = get_service()
    labels = LabelManager(service)
    counts = {"labelled": 0, "skipped": 0, "failed": 0}

    for i, mid in enumerate(list_message_ids(service, max_results=LIMIT), 1):
        m = get_message(service, mid)
        subject = m["subject"][:50]

        # Never label twice: a second run must not add a different AI/ label
        if labels.has_ai_label(m["label_ids"]):
            counts["skipped"] += 1
            print(f"{i:2}. SKIP (already labelled) | {subject}")
            continue

        body = clean_email(m["plain"], m["html"])
        try:
            category, conf = classify(m["from"], m["subject"], body)
        except ClassificationError as e:
            counts["failed"] += 1
            print(f"{i:2}. NO LABEL (classification failed: {e}) | {subject}")
            continue
        except Exception as e:  # network, rate limit, etc.
            counts["failed"] += 1
            print(f"{i:2}. NO LABEL ({type(e).__name__}) | {subject}")
            continue

        if dry_run:
            print(f"{i:2}. WOULD APPLY {PREFIX}{category} ({conf}) | {subject}")
        else:
            try:
                labels.apply(mid, category)
                print(f"{i:2}. APPLIED {PREFIX}{category} ({conf}) | {subject}")
            except HttpError as e:
                counts["failed"] += 1
                print(f"{i:2}. NO LABEL (Gmail error {e.resp.status}) | {subject}")
                continue
        counts["labelled"] += 1
        time.sleep(2.5)

    print(f"\nDone: {counts['labelled']} labelled, {counts['skipped']} skipped, {counts['failed']} failed")


if __name__ == "__main__":
    main()
