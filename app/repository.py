from datetime import datetime, timezone

from sqlalchemy import select

from .models import EmailLog


def get_log(session, message_id):
    """Return the log row for this email, or None if it was never processed."""
    return session.scalar(select(EmailLog).where(EmailLog.message_id == message_id))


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
