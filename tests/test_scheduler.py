import logging

import app.scheduler as sch
from app.gmail_client import AuthRequired
from app.pipeline import _new_counts


def counts(**over):
    c = _new_counts()
    c.update(over)
    return c


def test_scheduler_is_configured_for_safe_unattended_polling():
    s = sch.create_scheduler(blocking=False)
    job = s.get_job("poll") if s.running else s._pending_jobs[0][0]
    assert job.max_instances == 1 and job.coalesce is True
    assert job.trigger.interval.total_seconds() == 120            # POLL_INTERVAL_MINUTES=2


def test_blocking_and_background_flavours():
    from apscheduler.schedulers.background import BackgroundScheduler
    from apscheduler.schedulers.blocking import BlockingScheduler
    assert isinstance(sch.create_scheduler(blocking=True), BlockingScheduler)
    assert isinstance(sch.create_scheduler(blocking=False), BackgroundScheduler)


def test_poll_logs_a_summary(monkeypatch, caplog):
    monkeypatch.setattr(sch, "run_once", lambda **k: counts(labelled=2, review=1, skipped=5))
    with caplog.at_level(logging.INFO):
        sch.poll_job()
    assert "poll done: 2 labelled" in caplog.text and "1 need review" in caplog.text


def test_poll_reports_busy_pause_and_fatal(monkeypatch, caplog):
    with caplog.at_level(logging.INFO):
        monkeypatch.setattr(sch, "run_once", lambda **k: counts(busy=True))
        sch.poll_job()
        monkeypatch.setattr(sch, "run_once", lambda **k: counts(paused=True))
        sch.poll_job()
        monkeypatch.setattr(sch, "run_once", lambda **k: counts(fatal=True))
        sch.poll_job()
    assert "another run is in progress" in caplog.text
    assert "rate-limit pause is active" in caplog.text
    assert "A fatal error stopped this poll" in caplog.text


def test_poll_never_raises_even_when_login_expired_or_anything_breaks(monkeypatch, caplog):
    def expired(**k):
        raise AuthRequired("Gmail login missing or expired")
    monkeypatch.setattr(sch, "run_once", expired)
    sch.poll_job()
    assert "GMAIL LOGIN EXPIRED" in caplog.text

    monkeypatch.setattr(sch, "run_once", lambda **k: 1 / 0)
    sch.poll_job()
    assert "poll failed" in caplog.text


def test_poll_is_never_interactive(monkeypatch):
    seen = {}
    monkeypatch.setattr(sch, "run_once", lambda **k: seen.update(k) or counts())
    sch.poll_job()
    assert seen == {"dry_run": False, "interactive": False}
