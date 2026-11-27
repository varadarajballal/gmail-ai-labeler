"""Week 6 demo: simulated failures recover on their own.

The three failures are SIMULATED: the AI call is made to fail on purpose. The Gmail labelling
and the AI answers that follow the failures are REAL.

Before running: send yourself 3 NEW test emails and wait a minute for them to arrive.
Then:  python simulate_failures.py
"""
import os

# Short timings so the whole demo takes about a minute (environment variables beat .env)
os.environ["RETRY_BASE_SECONDS"] = "3"
os.environ["LLM_DELAY_SECONDS"] = "0.5"
os.environ["RATE_LIMIT_PAUSE_SECONDS"] = "5"

import time  # noqa: E402
from unittest.mock import patch  # noqa: E402

import groq  # noqa: E402
import httpx  # noqa: E402
from sqlalchemy import select  # noqa: E402

import app.pipeline as pl  # noqa: E402
from app.classifier import ClassificationError  # noqa: E402
from app.classifier import classify as real_classify  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.logging_setup import setup_logging  # noqa: E402
from app.models import RetryItem  # noqa: E402


def build_faults():
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return [
        ("HTTP 429 rate limit (retry-after 5 s)",
         groq.RateLimitError("simulated", body=None, response=httpx.Response(
             429, headers={"retry-after": "5"}, request=req))),
        ("network error", groq.APIConnectionError(request=req)),
        ("bad AI answer (invalid JSON)", ClassificationError("simulated: model returned invalid JSON")),
    ]


def queue_rows():
    with SessionLocal() as session:
        return list(session.scalars(select(RetryItem).order_by(RetryItem.id)))


def main():
    setup_logging()
    init_db()
    faults = build_faults()

    def flaky_classify(sender, subject, body):
        if faults:
            name, exc = faults.pop(0)
            print(f"   >>> SIMULATED FAILURE: {name}")
            raise exc
        return real_classify(sender, subject, body)

    with patch.object(pl, "classify", flaky_classify):
        for rnd in range(1, 21):
            print(f"\n=== Round {rnd} ===")
            c = pl.run_once(interactive=True)
            print("   result:", {k: v for k, v in c.items() if v})
            pending = [r for r in queue_rows() if r.status == "pending"]
            for r in pending:
                print(f"   waiting in retry queue: attempts={r.attempts}, next try "
                      f"{r.next_retry_at.strftime('%H:%M:%S')} UTC")

            nothing_to_do = not (c["labelled"] or c["failed"] or c["backfilled"] or c["paused"])
            if rnd == 1 and nothing_to_do:
                print("\nNo new emails to process. Send yourself 3 new test emails, wait a minute, run again.")
                return
            if rnd > 1 and not pending and not c["paused"]:
                break
            time.sleep(4)

    print("\n=== Final retry queue ===")
    for r in queue_rows():
        print(f"   {r.status:6} attempts={r.attempts} category={r.category or '-':12} last_error={r.last_error}")
    print("\nNow run:  python show_log.py")


if __name__ == "__main__":
    main()
