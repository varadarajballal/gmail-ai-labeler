from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from .models import EmailLog, RetryItem
from .retry import backoff_seconds


def get_log(session, message_id):
    """Return the log row for this email, or None if it was never processed."""
    return session.scalar(select(EmailLog).where(EmailLog.message_id == message_id))


def labelled_ids(session, message_ids):
    """Of these Gmail message IDs, which are already successfully handled? (one query)"""
    if not message_ids:
        return set()
    rows = session.scalars(
        select(EmailLog.message_id).where(
            EmailLog.message_id.in_(message_ids), EmailLog.status.in_(("labelled", "needs_review"))
        )
    )
    return set(rows)


def save_log(session, message_id, **fields):
    """Insert a row, or update it if this email is already logged (never a duplicate)."""
    row = get_log(session, message_id)
    if row is None:
        row = EmailLog(message_id=message_id, **fields)
        session.add(row)
    else:
        for key, value in fields.items():
            setattr(row, key, value)
        row.processed_at = datetime.now(timezone.utc)
    session.commit()
    return row


# ---------------------------------------------------------------- retry queue

def get_retry(session, message_id):
    return session.scalar(select(RetryItem).where(RetryItem.message_id == message_id))


def due_retry_ids(session, now):
    """Emails whose waiting time is over (even if they are no longer among the newest emails)."""
    rows = session.scalars(
        select(RetryItem.message_id)
        .where(RetryItem.status == "pending", RetryItem.next_retry_at <= now)
        .order_by(RetryItem.next_retry_at)
    )
    return list(rows)


def blocked_retry_ids(session, message_ids, now):
    """Of these emails, which must be left alone: still waiting for backoff, or given up (dead)?"""
    if not message_ids:
        return set()
    rows = session.execute(
        select(RetryItem.message_id, RetryItem.status, RetryItem.next_retry_at)
        .where(RetryItem.message_id.in_(message_ids))
    )
    blocked = set()
    for mid, status, next_at in rows:
        if status == "dead" or (status == "pending" and next_at is not None and next_at > now):
            blocked.add(mid)
    return blocked


def schedule_retry(session, message_id, error, now, base_seconds, max_attempts, max_delay,
                   permanent=False, category=None, confidence=None):
    """Record a failure. Retry later with exponential backoff, or mark 'dead' after too many."""
    row = get_retry(session, message_id)
    if row is None:
        row = RetryItem(message_id=message_id, attempts=0, status="pending", created_at=now)
        session.add(row)
    row.attempts += 1
    row.last_error = error[:300]
    row.updated_at = now
    if category is not None:                       # keep the AI's answer if we already have one
        row.category, row.confidence = category, confidence
    if permanent or row.attempts >= max_attempts:
        row.status, row.next_retry_at = "dead", None
    else:
        row.status = "pending"
        delay = backoff_seconds(row.attempts, base_seconds, max_delay)
        row.next_retry_at = now + timedelta(seconds=delay)
    session.commit()
    return row


def mark_retry_done(session, message_id, now):
    row = get_retry(session, message_id)
    if row is not None:
        row.status, row.next_retry_at, row.updated_at = "done", None, now
        session.commit()
