from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def _now():
    return datetime.now(timezone.utc)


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
