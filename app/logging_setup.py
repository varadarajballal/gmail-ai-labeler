import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path


def setup_logging():
    """Log to the screen AND to logs/labeler.log (the file is what you read after a 24-hour run)."""
    Path("logs").mkdir(exist_ok=True)
    root = logging.getLogger()
    if root.handlers:  # already configured (e.g. called twice)
        return
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")

    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root.addHandler(console)

    # Rotating: at most 5 files of about 1 MB, so the log can never fill your disk
    file_handler = RotatingFileHandler("logs/labeler.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8")
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)

    # Quieten noisy libraries
    logging.getLogger("googleapiclient").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("apscheduler").setLevel(logging.WARNING)
