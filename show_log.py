from sqlalchemy import func, select

from app.db import SessionLocal, init_db
from app.models import EmailLog


def main():
    init_db()
    with SessionLocal() as session:
        total = session.scalar(select(func.count()).select_from(EmailLog))
        print(f"Total rows in email_log: {total}\n")

        print("By status:")
        for status, n in session.execute(
            select(EmailLog.status, func.count()).group_by(EmailLog.status)
        ):
            print(f"  {status:10} {n}")

        print("\nBy category:")
        for category, n in session.execute(
            select(EmailLog.category, func.count()).group_by(EmailLog.category).order_by(func.count().desc())
        ):
            print(f"  {category or '-':14} {n}")

        print("\nMost recent 10 rows:")
        rows = session.scalars(select(EmailLog).order_by(EmailLog.processed_at.desc()).limit(10))
        for r in rows:
            conf = "-" if r.confidence is None else f"{r.confidence:.2f}"
            print(f"  {r.status:9} {r.category or '-':13} {conf:5} {r.source:14} | {r.subject[:45]}")


if __name__ == "__main__":
    main()
