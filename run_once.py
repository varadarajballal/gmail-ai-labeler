import logging
import sys

from app.logging_setup import setup_logging
from app.pipeline import run_once


def main():
    setup_logging()
    dry_run = "--dry-run" in sys.argv
    logging.getLogger("labeler").info(
        "DRY RUN: nothing is changed in Gmail or the database" if dry_run
        else "LIVE RUN: labels are applied and every email is logged")
    c = run_once(dry_run=dry_run, interactive=True)  # manual run: allowed to open the browser
    verb = "would be labelled" if dry_run else "newly labelled"
    logging.getLogger("labeler").info(
        "Done: %d %s, %d backfilled, %d already done, %d failed",
        c["labelled"], verb, c["backfilled"], c["skipped"], c["failed"])


if __name__ == "__main__":
    main()
