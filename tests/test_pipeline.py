"""The pipeline end to end, against a fake Gmail and a fake AI (see helpers.Env)."""
import threading
from datetime import timedelta
from unittest.mock import patch

import groq
import pytest
from sqlalchemy import func, select

import app.pipeline as pl
from app.classifier import ClassificationError, ConfigurationError
from app.config import settings
from app.db import SessionLocal
from app.gmail_client import AuthRequired
from app.models import EmailLog, RetryItem
from conftest import T0
from helpers import REQ, answering, gmail_err, groq_err, log_row, msg, raising, retry_row


def count(model):
    with SessionLocal() as s:
        return s.scalar(select(func.count()).select_from(model))


# ------------------------------------------------------------------ happy path
def test_new_emails_are_labelled_and_logged(make_env):
    e = make_env([msg("m1", "Your bank statement"), msg("m2", "Hello")], ai=answering("Finance", 0.93))
    c = e.poll(0)
    assert c["labelled"] == 2 and c["failed"] == 0 and e.modify.call_count == 2
    r = log_row("m1")
    assert (r.status, r.category, r.confidence, r.source, r.action_taken) == (
        "labelled", "Finance", 0.93, "llm", "label_applied")
    assert r.subject == "Your bank statement" and r.processed_at is not None


def test_already_handled_emails_are_skipped_so_there_are_no_duplicates(make_env):
    e = make_env([msg("m1")])
    e.poll(0)
    c = e.poll(10)
    assert c["skipped"] == 1 and c["labelled"] == 0 and e.ai_calls == 1 and e.modify.call_count == 1
    assert count(EmailLog) == 1


def test_label_is_created_once_for_many_emails(make_env):
    e = make_env([msg("a"), msg("b"), msg("c")], ai=answering("Work", 0.9))
    e.poll(0)
    assert e.created_label_names == ["AI/Work"]


def test_existing_ai_label_is_backfilled_without_calling_the_ai(make_env):
    e = make_env([msg("m1", label_ids=["INBOX", "L9"])])
    e.labels.list.return_value.execute.return_value = {
        "labels": [{"name": "INBOX", "id": "INBOX"}, {"name": "AI/Orders", "id": "L9"}]}
    c = e.poll(0)
    assert c["backfilled"] == 1 and e.ai_calls == 0 and e.modify.call_count == 0
    r = log_row("m1")
    assert (r.category, r.source, r.confidence) == ("Orders", "existing_label", None)


def test_email_text_is_cleaned_before_it_reaches_the_ai(make_env):
    seen = []
    e = make_env([msg("m1", plain="Real text\n> quoted\nSee https://tracking.example/x?y=1")],
                 ai=lambda s, sub, body: seen.append(body) or ("Other", 0.9))
    e.poll(0)
    assert seen == ["Real text\nSee [link]"]


def test_only_metadata_is_stored_never_the_email_body(make_env):
    e = make_env([msg("m1", plain="TOP SECRET BODY TEXT")])
    e.poll(0)
    assert "TOP SECRET" not in repr(vars(log_row("m1")))


def test_batch_size_is_passed_to_gmail(make_env, monkeypatch):
    from unittest.mock import MagicMock
    monkeypatch.setattr(settings, "batch_size", 2)
    e = make_env([msg("a"), msg("b"), msg("c")])
    spy = MagicMock(return_value=["a", "b", "c"])
    with patch.object(pl, "get_service", return_value=e.svc), patch.object(pl, "list_message_ids", spy), \
         patch.object(pl, "get_message", e._get), patch.object(pl, "classify", e._ai):
        pl.run_once()
    assert spy.call_args.args[1] == 2


# ------------------------------------------------------------------ retry queue
def test_transient_failure_is_queued_with_backoff_and_never_labelled(make_env):
    e = make_env([msg("a1")], ai=raising(groq.APIConnectionError(request=REQ),
                                         ClassificationError("bad json")))
    c = e.poll(0)
    r = retry_row("a1")
    assert c["failed"] == 1 and c["labelled"] == 0 and e.modify.call_count == 0
    assert (r.status, r.attempts, r.next_retry_at) == ("pending", 1, T0 + timedelta(seconds=60))
    assert log_row("a1").status == "failed" and log_row("a1").category is None

    c = e.poll(30)                                            # still waiting
    assert "a1" not in e.get_calls and e.ai_calls == 1 and c["failed"] == 0

    c = e.poll(61)                                            # second failure: wait doubles
    assert c["failed"] == 1 and retry_row("a1").next_retry_at == T0 + timedelta(seconds=61 + 120)

    e.poll(61 + 119)
    assert e.ai_calls == 2
    c = e.poll(61 + 121)                                      # third try works
    assert c["labelled"] == 1 and c["retried"] == 1 and e.modify.call_count == 1
    assert retry_row("a1").status == "done" and log_row("a1").status == "labelled"


def test_email_is_given_up_after_the_maximum_attempts(make_env):
    e = make_env([msg("b1")], ai=lambda s, sub, b: (_ for _ in ()).throw(ClassificationError("always bad")))
    for t in (0, 3600, 7200):
        e.poll(t)
    assert (retry_row("b1").status, retry_row("b1").attempts) == ("dead", 3)
    before = e.ai_calls
    c = e.poll(20000)
    assert e.ai_calls == before and e.modify.call_count == 0 and c["failed"] == 0


def test_permanent_error_is_given_up_at_once(make_env):
    e = make_env([msg("e1")], ai=raising(groq_err(groq.BadRequestError, 400)))
    c = e.poll(0)
    assert retry_row("e1").status == "dead" and retry_row("e1").attempts == 1 and c["dead"] == 1


def test_gmail_read_errors_are_classified(make_env):
    e = make_env([msg("i1"), msg("i2")])
    e.get_errors["i1"] = gmail_err(503)
    e.get_errors["i2"] = gmail_err(404)
    e.poll(0)
    assert retry_row("i1").status == "pending" and retry_row("i2").status == "dead"


def test_ai_answer_is_kept_when_only_the_gmail_label_failed(make_env):
    e = make_env([msg("f1")])
    e.modify.return_value.execute.side_effect = [gmail_err(503), None]
    c = e.poll(0)
    assert c["failed"] == 1 and retry_row("f1").category == "Finance" and e.ai_calls == 1
    c = e.poll(61)
    assert c["labelled"] == 1 and e.ai_calls == 1            # no second AI call
    assert retry_row("f1").status == "done" and log_row("f1").status == "labelled"


def test_due_retry_is_processed_even_after_it_left_the_newest_window(make_env):
    e = make_env([msg("g1")], ai=raising(ClassificationError("bad")))
    e.poll(0)
    c = e.poll(61, ids=[])
    assert c["labelled"] == 1 and "g1" in e.get_calls


def test_retry_of_an_email_that_was_labelled_by_hand_is_closed_as_backfill(make_env):
    e = make_env([msg("h1")], ai=raising(ClassificationError("bad")))
    e.poll(0)
    e.messages["h1"]["label_ids"] = ["INBOX", "L9"]
    e.labels.list.return_value.execute.return_value = {"labels": [{"name": "AI/Work", "id": "L9"}]}
    c = e.poll(61)
    assert c["backfilled"] == 1 and retry_row("h1").status == "done"


# ------------------------------------------------------------------ rate limits and fatal errors
def test_rate_limit_pauses_the_whole_poll_and_blames_no_email(make_env):
    state = {"first": True}

    def rl(sender, subject, body):
        if state["first"]:
            state["first"] = False
            raise groq_err(groq.RateLimitError, 429, **{"retry-after": "30"})
        return ("Finance", 0.9)

    e = make_env([msg("c1"), msg("c2"), msg("c3")], ai=rl)
    c = e.poll(0)
    assert c["paused"] and e.ai_calls == 1 and e.modify.call_count == 0
    assert count(EmailLog) == 0 and count(RetryItem) == 0

    c = e.poll(10)                                            # during the pause: Gmail not even contacted
    assert c["paused"] and e.service_calls == 0 and e.ai_calls == 1

    c = e.poll(31)
    assert c["labelled"] == 3 and not c["paused"]


def test_rate_limit_without_retry_after_uses_the_default_pause(make_env, monkeypatch):
    e = make_env([msg("c1")], ai=raising(groq_err(groq.RateLimitError, 429)))
    e.poll(0)
    assert pl._pause_until == T0 + timedelta(seconds=settings.rate_limit_pause_seconds)


@pytest.mark.parametrize("error", [groq_err(groq.AuthenticationError, 401), ConfigurationError("no key")])
def test_fatal_error_stops_the_poll_and_queues_nothing(make_env, error):
    e = make_env([msg("d1"), msg("d2")], ai=raising(error))
    c = e.poll(0)
    assert c["fatal"] and e.ai_calls == 1 and e.modify.call_count == 0 and count(RetryItem) == 0


# ------------------------------------------------------------------ dry run
def test_dry_run_changes_nothing(make_env):
    e = make_env([msg("h1")], ai=answering("Promotions", 0.99))
    c = e.poll(0, dry_run=True)
    assert c["labelled"] == 1 and e.modify.call_count == 0 and count(EmailLog) == 0


def test_dry_run_failures_are_not_queued_and_do_not_pause(make_env):
    e = make_env([msg("h1")], ai=raising(groq.APIConnectionError(request=REQ)))
    e.poll(0, dry_run=True)
    assert count(RetryItem) == 0 and count(EmailLog) == 0
    e2 = make_env([msg("h2")], ai=raising(groq_err(groq.RateLimitError, 429)))
    e2.poll(0, dry_run=True)
    assert pl._pause_until is None


# ------------------------------------------------------------------ confidence threshold, star, archive
def test_low_confidence_gets_only_the_review_label_and_is_not_reprocessed(make_env, monkeypatch):
    monkeypatch.setattr(settings, "enable_archive", True)
    monkeypatch.setattr(settings, "enable_star", True)
    e = make_env([msg("c1")], ai=answering("Finance", 0.55))
    c = e.poll(0)
    assert c["review"] == 1 and c["labelled"] == 0 and e.created_label_names == ["AI/Review"]
    assert set(e.last_body) == {"addLabelIds"}
    r = log_row("c1")
    assert (r.status, r.category, r.confidence, r.action_taken) == ("needs_review", "Finance", 0.55, "review_label_applied")
    c2 = e.poll(10)
    assert e.ai_calls == 1 and c2["skipped"] == 1


def test_defaults_never_star_or_archive(make_env):
    e = make_env([msg("b1"), msg("b2")], ai=answering("Promotions", 0.99))
    c = e.poll(0)
    assert c["labelled"] == 2 and c["archived"] == 0 and c["starred"] == 0
    assert set(e.last_body) == {"addLabelIds"} and len(e.last_body["addLabelIds"]) == 1


def test_archive_and_star_follow_the_rules_when_switched_on(make_env, monkeypatch):
    monkeypatch.setattr(settings, "enable_archive", True)
    monkeypatch.setattr(settings, "enable_star", True)
    monkeypatch.setattr(settings, "archive_categories", "Promotions,Finance,Urgent")
    answers = {"promo": ("Promotions", 0.97), "invoice": ("Finance", 0.99), "urgent!": ("Urgent", 0.96),
               "weak promo": ("Promotions", 0.80)}
    e = make_env([msg("d1", "promo"), msg("d2", "invoice"), msg("d3", "urgent!"), msg("d4", "weak promo")],
                 ai=lambda s, sub, b: answers[sub])
    c = e.poll(0)
    calls = {k.kwargs["id"]: k.kwargs["body"] for k in e.modify.call_args_list}
    assert calls["d1"].get("removeLabelIds") == ["INBOX"] and "STARRED" not in calls["d1"]["addLabelIds"]
    assert "removeLabelIds" not in calls["d2"]                    # Finance is never archived
    assert "STARRED" in calls["d3"]["addLabelIds"] and "removeLabelIds" not in calls["d3"]
    assert "removeLabelIds" not in calls["d4"]                    # below ARCHIVE_MIN_CONFIDENCE
    assert (c["archived"], c["starred"], c["labelled"]) == (1, 1, 4)
    assert log_row("d1").action_taken == "label_applied+archived"


def test_retry_after_gmail_failure_still_archives_together_with_the_label(make_env, monkeypatch):
    monkeypatch.setattr(settings, "enable_archive", True)
    e = make_env([msg("e1")], ai=answering("Newsletters", 0.95))
    e.modify.return_value.execute.side_effect = [gmail_err(503), None]
    c1 = e.poll(0)
    c2 = e.poll(61)
    assert c1["failed"] == 1 and c2["archived"] == 1 and e.ai_calls == 1
    assert e.last_body.get("removeLabelIds") == ["INBOX"]


def test_dry_run_with_archive_on_changes_nothing(make_env, monkeypatch):
    monkeypatch.setattr(settings, "enable_archive", True)
    e = make_env([msg("f1")], ai=answering("Promotions", 0.99))
    e.poll(0, dry_run=True)
    assert e.modify.call_count == 0 and log_row("f1") is None


# ------------------------------------------------------------------ one run at a time
def test_second_run_while_one_is_active_returns_busy_and_the_lock_is_released(monkeypatch):
    started, release = threading.Event(), threading.Event()

    def slow_service(interactive=False):
        started.set()
        release.wait(5)
        raise AuthRequired("stop here")

    monkeypatch.setattr(pl, "get_service", slow_service)
    result = {}

    def first():
        try:
            pl.run_once()
        except AuthRequired:
            result["first"] = "auth"

    t = threading.Thread(target=first)
    t.start()
    assert started.wait(5)
    second = pl.run_once()
    release.set()
    t.join()
    assert second["busy"] is True and result["first"] == "auth"
    assert pl._run_lock.acquire(blocking=False)
    pl._run_lock.release()


def test_login_expiry_propagates_to_the_caller(monkeypatch):
    monkeypatch.setattr(pl, "get_service", lambda interactive=False: (_ for _ in ()).throw(AuthRequired("login")))
    with pytest.raises(AuthRequired):
        pl.run_once()


def test_dry_run_does_not_write_even_for_already_labelled_emails(make_env):
    e = make_env([msg("m1", label_ids=["INBOX", "L9"])])
    e.labels.list.return_value.execute.return_value = {"labels": [{"name": "AI/Orders", "id": "L9"}]}
    c = e.poll(0, dry_run=True)
    assert c["backfilled"] == 1 and count(EmailLog) == 0
