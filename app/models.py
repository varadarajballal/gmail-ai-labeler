from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def _now():
    return datetime.now(timezone.utc)


def _now_utc_naive():
    """UTC time without timezone info. The retry queue stores and compares times this way."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class EmailLog(Base):
    """One row per processed email. We store metadata only, never the email body."""

    __tablename__ = "email_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    # unique=True is the guarantee that one email can never be logged twice
    message_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    sender: Mapped[str] = mapped_column(String(200), default="")
    subject: Mapped[str] = mapped_column(String(300), default="")
    category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(20))        # "labelled" or "failed"
    action_taken: Mapped[str] = mapped_column(String(30))  # "label_applied" or "none"
    source: Mapped[str] = mapped_column(String(20))        # "llm" or "existing_label"
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RetryItem(Base):
    """Emails that failed and are waiting to be tried again (or were given up on)."""

    __tablename__ = "retry_queue"

    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    attempts: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(10))        # "pending", "done" or "dead"
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # UTC
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # If the AI already answered but labelling failed, keep the answer: no second AI call needed
    category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now_utc_naive)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now_utc_naive)
