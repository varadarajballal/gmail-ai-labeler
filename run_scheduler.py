import logging

from app.config import settings
from app.logging_setup import setup_logging
from app.scheduler import create_scheduler


def main():
    setup_logging()
    log = logging.getLogger("labeler")
    log.info("Starting: checking Gmail every %d minute(s). Press Ctrl+C to stop.",
             settings.poll_interval_minutes)
    scheduler = create_scheduler(blocking=True)
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        log.info("Stopped by user.")


if __name__ == "__main__":
    main()
