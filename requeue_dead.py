"""Give 'dead' emails (ones the system stopped retrying) another chance.

Use this after you have fixed the cause, for example a wrong API key or a long outage.
"""
from sqlalchemy import select

from app.db import SessionLocal, init_db
from app.models import RetryItem
from app.retry import utcnow


def main():
    init_db()
    with SessionLocal() as session:
        dead = list(session.scalars(select(RetryItem).where(RetryItem.status == "dead")))
        if not dead:
            print("No dead emails. Nothing to do.")
            return
        print(f"{len(dead)} dead email(s):")
        for r in dead:
            print(f"  {r.message_id}  attempts={r.attempts}  last_error={r.last_error}")
        if input("\nPut them back in the queue to be retried now? [y/N] ").strip().lower() != "y":
            print("Cancelled. Nothing changed.")
            return
        for r in dead:
            r.status, r.attempts, r.next_retry_at, r.updated_at = "pending", 0, utcnow(), utcnow()
        session.commit()
        print("Done. They will be retried at the next poll.")


if __name__ == "__main__":
    main()
