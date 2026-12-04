"""Shared test set-up.

SAFETY: the environment variables below are set BEFORE the app is imported, so the tests use a
temporary database and fake keys, never your real .env values, your real database or the real
Gmail / Groq services. (Environment variables beat .env in pydantic-settings.)
"""
import os
import tempfile
from datetime import datetime, timedelta

from cryptography.fernet import Fernet

_TMP = tempfile.mkdtemp(prefix="labeler-tests-")
TEST_API_KEY = "test-api-key-0123456789"
TEST_FERNET_KEY = Fernet.generate_key().decode()

os.environ.update({
    "DATABASE_URL": f"sqlite:///{_TMP}/test.db",
    "GROQ_API_KEY": "test-groq-key", "GROQ_MODEL": "test-model",
    "BATCH_SIZE": "50", "LLM_DELAY_SECONDS": "0", "POLL_INTERVAL_MINUTES": "2",
    "RETRY_BASE_SECONDS": "60", "RETRY_MAX_ATTEMPTS": "3", "RETRY_MAX_DELAY_SECONDS": "3600",
    "RATE_LIMIT_PAUSE_SECONDS": "60",
    "CONFIDENCE_THRESHOLD": "0.70", "ENABLE_STAR": "false", "ENABLE_ARCHIVE": "false",
    "STAR_CATEGORIES": "Urgent", "ARCHIVE_CATEGORIES": "Promotions,Newsletters",
    "ARCHIVE_MIN_CONFIDENCE": "0.90",
    "API_KEY": TEST_API_KEY, "TOKEN_ENCRYPTION_KEY": TEST_FERNET_KEY, "RUN_SCHEDULER": "false",
})

import pytest  # noqa: E402
from sqlalchemy import delete  # noqa: E402

import app.classifier as classifier  # noqa: E402
import app.ratelimit as ratelimit  # noqa: E402
import app.pipeline as pl  # noqa: E402
import app.repository as repo  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.models import EmailLog, RetryItem  # noqa: E402
from app.retry import backoff_seconds  # noqa: E402
from helpers import Env  # noqa: E402

T0 = datetime(2026, 11, 27, 10, 0, 0)


@pytest.fixture(autouse=True)
def clean_state(monkeypatch, tmp_path):
    """Every test starts with empty tables, no pause, a fresh AI client and its own folder
    (token files are written to the current folder)."""
    init_db()
    with SessionLocal() as s:
        s.execute(delete(EmailLog))
        s.execute(delete(RetryItem))
        s.commit()
    monkeypatch.setattr(pl, "_pause_until", None)
    monkeypatch.setattr(classifier, "_client", None)
    ratelimit.reset_all()
    monkeypatch.chdir(tmp_path)


class Clock:
    def __init__(self):
        self.now = T0

    def at(self, seconds):
        self.now = T0 + timedelta(seconds=seconds)


@pytest.fixture
def clock(monkeypatch):
    """A fake clock, and backoff without random jitter, so waiting times are exact."""
    c = Clock()
    monkeypatch.setattr(pl, "_clock", lambda: c.now)
    monkeypatch.setattr(repo, "backoff_seconds", lambda a, b, m: backoff_seconds(a, b, m, jitter=False))
    return c


@pytest.fixture
def make_env(clock):
    """Factory for a fake Gmail + fake AI that each test scripts."""
    return lambda messages, ai=None: Env(messages, clock, ai)
