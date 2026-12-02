"""The small command-line scripts and the database set-up."""
import logging
import sys
from unittest.mock import patch

import pytest

import app.db as db
import run_once as run_once_script
import show_log
import requeue_dead
from app.db import SessionLocal
from app.logging_setup import setup_logging
from app.models import EmailLog, RetryItem
from app.pipeline import _new_counts
from conftest import T0


def test_init_db_is_safe_to_call_twice():
    db.init_db()
    db.init_db()


def test_sqlite_folder_is_created(tmp_path):
    target = tmp_path / "deep" / "folder" / "x.db"
    db._ensure_sqlite_folder(f"sqlite:///{target}")
    assert target.parent.is_dir()
    db._ensure_sqlite_folder("sqlite:///:memory:")           # must not create anything or fail
    db._ensure_sqlite_folder("postgresql://u:p@h/db")        # non-sqlite URLs are left alone


def test_message_id_is_unique():
    from sqlalchemy.exc import IntegrityError
    with SessionLocal() as s:
        row = dict(sender="a", subject="b", status="labelled", action_taken="x", source="llm")
        s.add(EmailLog(message_id="dup", **row))
        s.commit()
        s.add(EmailLog(message_id="dup", **row))
        with pytest.raises(IntegrityError):
            s.commit()


def test_logging_goes_to_a_rotating_file(tmp_path):
    root = logging.getLogger()
    saved = root.handlers[:]
    root.handlers = []
    try:
        setup_logging()
        setup_logging()                                       # second call must not duplicate handlers
        assert len(root.handlers) == 2
        logging.getLogger("labeler").info("hello file")
        for h in root.handlers:
            h.flush()
        assert "hello file" in (tmp_path / "logs" / "labeler.log").read_text(encoding="utf-8")
    finally:
        for h in root.handlers:
            h.close()
        root.handlers = saved


def test_run_once_script_reports_a_summary(monkeypatch, caplog):
    c = _new_counts()
    c.update(labelled=3, review=1)
    monkeypatch.setattr(run_once_script, "run_once", lambda **k: c)
    monkeypatch.setattr(run_once_script, "setup_logging", lambda: None)
    monkeypatch.setattr(sys, "argv", ["run_once.py", "--dry-run"])
    with caplog.at_level(logging.INFO):
        run_once_script.main()
    assert "DRY RUN" in caplog.text and "3 would be labelled" in caplog.text and "1 need review" in caplog.text


def test_show_log_prints_totals_and_retry_queue(capsys):
    with SessionLocal() as s:
        s.add(EmailLog(message_id="1", sender="a", subject="Hi there", category="Work", confidence=0.9,
                       status="labelled", action_taken="label_applied", source="llm"))
        s.add(RetryItem(message_id="r", attempts=2, status="pending", next_retry_at=T0, last_error="boom"))
        s.commit()
    show_log.main()
    out = capsys.readouterr().out
    assert "Total rows in email_log: 1" in out and "Work" in out and "pending" in out and "boom" in out


def test_show_log_on_an_empty_database(capsys):
    show_log.main()
    assert "(empty" in capsys.readouterr().out


def test_requeue_dead_puts_dead_emails_back(capsys):
    with SessionLocal() as s:
        s.add(RetryItem(message_id="d", attempts=5, status="dead", next_retry_at=T0))
        s.commit()
    with patch("builtins.input", return_value="n"):
        requeue_dead.main()
    with SessionLocal() as s:
        assert s.query(RetryItem).one().status == "dead"
    with patch("builtins.input", return_value="y"):
        requeue_dead.main()
    with SessionLocal() as s:
        row = s.query(RetryItem).one()
        assert (row.status, row.attempts) == ("pending", 0)
    requeue_dead.main()
    assert "No dead emails" in capsys.readouterr().out
