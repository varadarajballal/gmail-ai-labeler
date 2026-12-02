from datetime import timedelta

import app.repository as repo
from app.db import SessionLocal
from conftest import T0


def log(session, mid, status="labelled", **kw):
    fields = dict(sender="a@b.c", subject="s", category="Work", confidence=0.9, status=status,
                  action_taken="label_applied", source="llm", error=None)
    fields.update(kw)
    return repo.save_log(session, mid, **fields)


def test_save_log_inserts_then_updates_without_duplicates():
    with SessionLocal() as s:
        first = log(s, "m1", status="failed", category=None)
        again = log(s, "m1", status="labelled", category="Finance")
        assert first.id == again.id
        assert (again.status, again.category) == ("labelled", "Finance")
        assert repo.get_log(s, "nope") is None


def test_labelled_ids_counts_labelled_and_needs_review_but_not_failed():
    with SessionLocal() as s:
        log(s, "a", "labelled")
        log(s, "b", "needs_review")
        log(s, "c", "failed")
        assert repo.labelled_ids(s, ["a", "b", "c", "d"]) == {"a", "b"}
        assert repo.labelled_ids(s, []) == set()


def test_first_failure_waits_the_base_time(clock):
    with SessionLocal() as s:
        row = repo.schedule_retry(s, "m", "boom", T0, 60, 3, 3600)
        assert (row.status, row.attempts, row.next_retry_at) == ("pending", 1, T0 + timedelta(seconds=60))


def test_waiting_time_doubles_and_email_dies_after_max_attempts(clock):
    with SessionLocal() as s:
        r1 = repo.schedule_retry(s, "m", "e1", T0, 60, 3, 3600)
        r2 = repo.schedule_retry(s, "m", "e2", T0, 60, 3, 3600)
        assert r2.next_retry_at == T0 + timedelta(seconds=120) and r2.last_error == "e2"
        r3 = repo.schedule_retry(s, "m", "e3", T0, 60, 3, 3600)
        assert (r3.status, r3.attempts) == ("dead", 3)


def test_permanent_failure_dies_immediately(clock):
    with SessionLocal() as s:
        assert repo.schedule_retry(s, "m", "gone", T0, 60, 3, 3600, permanent=True).status == "dead"


def test_answer_is_kept_for_the_retry(clock):
    with SessionLocal() as s:
        repo.schedule_retry(s, "m", "gmail down", T0, 60, 3, 3600, category="Finance", confidence=0.9)
        row = repo.get_retry(s, "m")
        assert (row.category, row.confidence) == ("Finance", 0.9)


def test_long_error_text_is_truncated(clock):
    with SessionLocal() as s:
        assert len(repo.schedule_retry(s, "m", "x" * 1000, T0, 60, 3, 3600).last_error) == 300


def test_due_and_blocked_ids(clock):
    with SessionLocal() as s:
        repo.schedule_retry(s, "soon", "e", T0, 60, 3, 3600)       # due at T0+60
        repo.schedule_retry(s, "dead", "e", T0, 60, 3, 3600, permanent=True)
        later = T0 + timedelta(seconds=61)
        assert repo.due_retry_ids(s, T0) == []
        assert repo.due_retry_ids(s, later) == ["soon"]
        assert repo.blocked_retry_ids(s, ["soon", "dead", "other"], T0) == {"soon", "dead"}
        assert repo.blocked_retry_ids(s, ["soon", "dead", "other"], later) == {"dead"}
        assert repo.blocked_retry_ids(s, [], T0) == set()


def test_mark_retry_done_removes_it_from_the_waiting_lists(clock):
    with SessionLocal() as s:
        repo.schedule_retry(s, "m", "e", T0, 60, 3, 3600)
        repo.mark_retry_done(s, "m", T0)
        assert repo.get_retry(s, "m").status == "done"
        assert repo.due_retry_ids(s, T0 + timedelta(days=1)) == []
        repo.mark_retry_done(s, "never-queued", T0)      # harmless
