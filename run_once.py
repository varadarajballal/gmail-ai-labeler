import logging
import sys

from app.logging_setup import setup_logging
from app.pipeline import run_once


def main():
    setup_logging()
    dry_run = "--dry-run" in sys.argv
    log = logging.getLogger("labeler")
    log.info("DRY RUN: nothing is changed in Gmail or the database" if dry_run
             else "LIVE RUN: labels are applied and every email is logged")
    c = run_once(dry_run=dry_run, interactive=True)  # manual run: allowed to open the browser
    verb = "would be labelled" if dry_run else "labelled"
    log.info("Done: %d %s (%d were retries), %d need review, %d starred, %d archived, "
             "%d backfilled, %d already done, %d failed (%d given up)%s",
             c["labelled"], verb, c["retried"], c["review"], c["starred"], c["archived"],
             c["backfilled"], c["skipped"], c["failed"], c["dead"], "  [stopped early: rate limit]" if c["paused"] else "")


if __name__ == "__main__":
    main()
