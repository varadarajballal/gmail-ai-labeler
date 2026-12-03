import csv
import os

import pytest

from app import evaluation as ev
from app.actions import NEVER_ARCHIVE
from app.categories import CATEGORIES


def row(true, pred, conf=0.9, **kw):
    return {"true": true, "pred": pred, "conf": conf, **kw}


ROWS = [row("Finance", "Finance"), row("Finance", "Bills"), row("Bills", "Bills"),
        row("Orders", "Orders", 0.6), row("Orders", None, None)]       # last one: the AI call failed


def test_failed_calls_are_not_counted_as_answered():
    assert ev.accuracy(ROWS) == (3, 4)
    assert ev.accuracy([]) == (0, 0)
    assert ev.percent(3, 4) == 75.0 and ev.percent(0, 0) == 0.0


def test_precision_recall_f1():
    r = ev.per_category(ROWS, ["Finance", "Bills", "Orders", "Travel"])
    assert r["Finance"] == {"support": 2, "precision": 1.0, "recall": 0.5, "f1": pytest.approx(2 / 3)}
    assert r["Bills"]["precision"] == 0.5 and r["Bills"]["recall"] == 1.0
    assert r["Orders"]["support"] == 1 and r["Orders"]["recall"] == 1.0   # the failed Orders row is ignored
    assert r["Travel"] == {"support": 0, "precision": None, "recall": None, "f1": None}


def test_f1_is_zero_when_nothing_is_right():
    r = ev.per_category([row("A", "B"), row("B", "A")], ["A", "B"])
    assert r["A"]["f1"] == 0.0


def test_most_common_mistakes():
    rows = [row("Finance", "Bills")] * 3 + [row("Jobs", "Work")] + [row("Work", "Work")]
    assert ev.top_confusions(rows, n=1) == [(("Finance", "Bills"), 3)]
    assert len(ev.top_confusions(rows)) == 2


def test_accuracy_by_group():
    rows = [row("A", "A", difficulty="easy"), row("A", "B", difficulty="hard"), row("A", "A", difficulty="hard")]
    assert ev.by_group(rows, "difficulty") == {"easy": (1, 1), "hard": (1, 2)}


def test_confidence_bins_show_accuracy_per_range():
    rows = [row("A", "A", 0.75), row("A", "B", 0.85), row("A", "A", 0.92), row("A", "A", 0.99), row("A", "B", 0.99)]
    bins = ev.confidence_bins(rows)
    assert [(b["n"], b["correct"]) for b in bins] == [(1, 1), (1, 0), (1, 1), (2, 1)]
    assert bins[-1]["high"] == 1.0


def test_threshold_tradeoff():
    rows = [row("A", "A", 0.95), row("A", "B", 0.6), row("A", "A", 0.6), row("A", "B", 0.99)]
    t = {x["threshold"]: x for x in ev.threshold_tradeoff(rows, thresholds=(0.5, 0.9))}
    assert t[0.5]["auto_labelled"] == 4 and t[0.5]["mistakes_caught"] == 0
    assert (t[0.9]["auto_labelled"], t[0.9]["auto_correct"], t[0.9]["sent_to_review"]) == (2, 1, 2)
    assert t[0.9]["mistakes_caught"] == 1      # the 0.6 mistake goes to review; the 0.99 mistake slips through


def test_wrong_archive_risk_counts_only_confident_archivable_mistakes_on_important_mail():
    assert {"Urgent", "Finance"} <= NEVER_ARCHIVE
    rows = [
        row("Urgent", "Promotions", 0.95, id="bad1"),      # important, mislabelled, confident: DANGER
        row("Finance", "Newsletters", 0.92, id="bad2"),
        row("Urgent", "Promotions", 0.80, id="ok-low-conf"),   # below ARCHIVE_MIN_CONFIDENCE
        row("Urgent", "Urgent", 0.99, id="ok-right"),
        row("Urgent", "Work", 0.99, id="ok-not-archivable"),   # Work is not an archive category
        row("Promotions", "Promotions", 0.99, id="ok-not-important"),
        row("Urgent", None, None, id="ok-failed"),
    ]
    r = ev.wrong_archive_risk(rows, {"Promotions", "Newsletters"}, threshold=0.7, archive_min_confidence=0.9)
    assert r == {"important_emails": 6, "would_be_archived": 2, "ids": ["bad1", "bad2"]}


# ---------------------------------------------------------------- the dataset itself
DATASET = os.path.join(os.path.dirname(__file__), "..", "eval", "dataset.csv")


@pytest.fixture(scope="module")
def dataset():
    with open(DATASET, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_dataset_covers_every_category_evenly(dataset):
    assert len(dataset) >= 100
    counts = {c: sum(1 for r in dataset if r["true_category"] == c) for c in CATEGORIES}
    assert all(n == 8 for n in counts.values()), counts


def test_dataset_rows_are_valid_and_unique(dataset):
    assert len({r["id"] for r in dataset}) == len(dataset)
    assert len({(r["subject"], r["body"]) for r in dataset}) == len(dataset)
    for r in dataset:
        assert r["true_category"] in CATEGORIES
        assert r["split"] in {"dev", "test"} and r["difficulty"] in {"easy", "hard"}
        assert r["subject"].strip() and r["body"].strip() and "@" in r["sender"]


def test_dataset_split_is_balanced_so_the_final_test_is_fair(dataset):
    for split in ("dev", "test"):
        part = [r for r in dataset if r["split"] == split]
        assert len(part) == 64
        assert {r["true_category"] for r in part} == set(CATEGORIES)
        assert sum(1 for r in part if r["difficulty"] == "hard") == 16


def test_dataset_uses_only_fake_addresses(dataset):
    assert all(r["sender"].endswith(".example") for r in dataset)


def test_dataset_includes_prompt_injection_attempts(dataset):
    assert sum(1 for r in dataset if "ignore" in r["body"].lower() and "instructions" in r["body"].lower()) >= 2
