"""The two command-line tools of Week 10, run against a fake AI and a tiny copy of the dataset."""
import csv
import os
import shutil

import pytest

import evaluate
import real_eval
from app.config import settings
from app.db import SessionLocal
from app.models import EmailLog

REAL_DATASET = os.path.join(os.path.dirname(__file__), "..", "eval", "dataset.csv")


@pytest.fixture
def ds(tmp_path):
    folder = tmp_path / "eval"
    folder.mkdir()
    shutil.copy(REAL_DATASET, folder / "dataset.csv")
    return str(folder / "dataset.csv")


def perfect_ai(monkeypatch, wrong_for=()):
    """A fake AI that gives the right answer (looked up from the dataset), except for some emails."""
    truth = {r["subject"]: r["true_category"] for r in csv.DictReader(open(REAL_DATASET, encoding="utf-8"))}
    calls = []

    def fake(sender, subject, body):
        calls.append(subject)
        return ("Other", 0.55) if subject in wrong_for else (truth[subject], 0.95)
    monkeypatch.setattr(evaluate, "classify", fake)
    return calls


def results(ds, tag="t", split="dev"):
    path = os.path.join(os.path.dirname(ds), f"results_{tag}_{split}.csv")
    return list(csv.DictReader(open(path, encoding="utf-8")))


def test_evaluate_runs_and_reports_accuracy(ds, monkeypatch, capsys):
    perfect_ai(monkeypatch, wrong_for={"Reset your password"})
    assert evaluate.main(["--dataset", ds, "--tag", "t"]) == 0
    out = capsys.readouterr().out
    assert "63/64 = 98.4%" in out and "Security -> Other" in out
    assert "Wrong-archive risk: 0 of" in out
    assert "Reset your password" in out                      # dev split shows the mistakes
    rows = results(ds)
    assert len(rows) == 64 and all(r["prompt_sha"] == evaluate.prompt_sha() for r in rows)


def test_test_split_hides_the_mistakes(ds, monkeypatch, capsys):
    truth = {r["subject"] for r in csv.DictReader(open(REAL_DATASET, encoding="utf-8")) if r["split"] == "test"}
    wrong = {sorted(truth)[0]}
    perfect_ai(monkeypatch, wrong_for=wrong)
    evaluate.main(["--dataset", ds, "--split", "test", "--tag", "t"])
    out = capsys.readouterr().out
    assert "Details hidden on purpose" in out and sorted(wrong)[0] not in out.split("=== RESULTS")[1]
    assert "MISS" not in out and sorted(wrong)[0] not in out    # not even in the live progress lines
    assert "[1/64] E" in out


def test_a_stopped_run_continues_where_it_stopped(ds, monkeypatch, capsys):
    calls = perfect_ai(monkeypatch)
    evaluate.main(["--dataset", ds, "--tag", "t", "--limit", "10"])
    assert len(calls) == 10
    calls.clear()
    evaluate.main(["--dataset", ds, "--tag", "t", "--limit", "15"])
    assert len(calls) == 5 and len(results(ds)) == 15
    assert "Continuing: 10 emails already done" in capsys.readouterr().out


def test_failed_emails_are_retried_on_the_next_run(ds, monkeypatch):
    perfect_ai(monkeypatch)
    real = evaluate.classify
    state = {"n": 0}

    def flaky(sender, subject, body):
        state["n"] += 1
        if state["n"] == 2:
            raise ValueError("boom")                     # unknown error -> retried twice, then recorded
        return real(sender, subject, body)
    monkeypatch.setattr(evaluate, "classify", flaky)
    monkeypatch.setattr(evaluate.time, "sleep", lambda s: None)
    evaluate.main(["--dataset", ds, "--tag", "t", "--limit", "3"])
    rows = results(ds)
    assert len(rows) == 3 and all(not r["error"] for r in rows)   # the retry inside predict() worked


def test_error_rows_are_kept_then_retried_by_a_second_run(ds, monkeypatch, capsys):
    from app.classifier import ClassificationError
    perfect_ai(monkeypatch)
    real = evaluate.classify
    monkeypatch.setattr(evaluate.time, "sleep", lambda s: None)

    def bad_for_one(sender, subject, body):
        if subject.startswith("Client portal"):
            raise ClassificationError("bad answer")      # a bad AI answer is retried twice, then recorded
        return real(sender, subject, body)
    monkeypatch.setattr(evaluate, "classify", bad_for_one)
    evaluate.main(["--dataset", ds, "--tag", "t", "--limit", "4"])
    assert sum(1 for r in results(ds) if r["error"]) == 1
    assert "got no answer" in capsys.readouterr().out
    monkeypatch.setattr(evaluate, "classify", real)
    evaluate.main(["--dataset", ds, "--tag", "t", "--limit", "4"])
    assert all(not r["error"] for r in results(ds))


def test_changing_the_prompt_requires_a_new_tag(ds, monkeypatch, capsys):
    perfect_ai(monkeypatch)
    evaluate.main(["--dataset", ds, "--tag", "t", "--limit", "2"])
    monkeypatch.setattr(evaluate, "_system_prompt", lambda: "a different prompt")
    assert evaluate.main(["--dataset", ds, "--tag", "t", "--limit", "2"]) == 2
    assert "Use a new --tag" in capsys.readouterr().out
    assert evaluate.main(["--dataset", ds, "--tag", "t2", "--limit", "2"]) == 0


def test_a_setup_error_stops_clearly_and_keeps_finished_work(ds, monkeypatch, capsys):
    from app.classifier import ConfigurationError
    perfect_ai(monkeypatch)
    real = evaluate.classify
    state = {"n": 0}

    def breaks_on_third(s, subj, b):
        state["n"] += 1
        if state["n"] == 3:
            raise ConfigurationError("GROQ_API_KEY missing in .env")
        return real(s, subj, b)
    monkeypatch.setattr(evaluate, "classify", breaks_on_third)
    assert evaluate.main(["--dataset", ds, "--tag", "t"]) == 1
    assert "STOPPED" in capsys.readouterr().out and len(results(ds)) == 2


def test_rate_limit_waits_and_then_continues(monkeypatch):
    import groq
    from helpers import groq_err
    waits, state = [], {"n": 0}

    def limited(sender, subject, body):
        state["n"] += 1
        if state["n"] == 1:
            raise groq_err(groq.RateLimitError, 429, **{"retry-after": "7"})
        return "Work", 0.9
    monkeypatch.setattr(evaluate, "classify", limited)
    monkeypatch.setattr(evaluate.time, "sleep", waits.append)
    assert evaluate.predict({"sender": "a", "subject": "b", "body": "c"}) == ("Work", 0.9, "")
    assert waits == [7.0]


def test_fatal_errors_are_raised_not_recorded(monkeypatch):
    import groq
    from helpers import groq_err
    monkeypatch.setattr(evaluate, "classify", lambda *a: (_ for _ in ()).throw(groq_err(groq.AuthenticationError, 401)))
    with pytest.raises(groq.AuthenticationError):
        evaluate.predict({"sender": "a", "subject": "b", "body": "c"})


# ------------------------------------------------------------------ real emails
def add_logs():
    with SessionLocal() as s:
        for i, (cat, subj, src) in enumerate([("Finance", "Salary credit", "llm"), ("Promotions", "Sale!", "llm"),
                                               ("Work", "Standup notes", "existing_label"), (None, "Failed one", "llm")]):
            s.add(EmailLog(message_id=f"id{i}", sender="a@b.c", subject=subj, category=cat, confidence=0.9,
                           status="labelled" if cat else "failed", action_taken="x", source=src))
        s.commit()


def test_real_export_hides_the_ai_answer_and_protects_existing_labels(tmp_path, capsys):
    add_logs()
    path = str(tmp_path / "eval" / "real_labels.csv")
    assert real_eval.export(path) == 0
    text = open(path, encoding="utf-8-sig").read()
    rows = list(csv.DictReader(text.splitlines()))
    assert [r["subject"] for r in rows] == ["Salary credit", "Sale!", "Standup notes"]   # failed one skipped
    assert "Finance" not in text and "Promotions" not in text                            # AI answers not shown
    assert real_eval.export(path) == 1 and "already exists" in capsys.readouterr().out   # no accidental overwrite
    assert real_eval.export(path, force=True) == 0


def test_real_score_compares_your_labels_with_the_ai(tmp_path, capsys):
    add_logs()
    path = str(tmp_path / "real_labels.csv")
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=real_eval.FIELDS)
        w.writeheader()
        w.writerow({"message_id": "id0", "sender": "a", "subject": "Salary credit", "my_label": "finance"})   # case-insensitive
        w.writerow({"message_id": "id1", "sender": "a", "subject": "Sale!", "my_label": "Newsletters"})      # disagreement
        w.writerow({"message_id": "id2", "sender": "a", "subject": "Standup notes", "my_label": "Pizza"})    # invalid
        w.writerow({"message_id": "id9", "sender": "a", "subject": "Unknown id", "my_label": "Work"})        # not in DB
    assert real_eval.score(path) == 0
    out = capsys.readouterr().out
    assert "1/2 = 50.0%" in out and "1 x  Newsletters -> Promotions" in out
    assert "you=Newsletters" in out and "'Pizza'" in out


def test_real_score_needs_labels_and_a_file(tmp_path, capsys):
    assert real_eval.score(str(tmp_path / "nope.csv")) == 1
    add_logs()
    path = str(tmp_path / "empty.csv")
    real_eval.export(path)
    assert real_eval.score(path) == 1 and "No labelled rows" in capsys.readouterr().out
