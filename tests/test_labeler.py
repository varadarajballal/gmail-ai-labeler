from unittest.mock import MagicMock

import pytest
from googleapiclient.errors import HttpError

from app.labeler import PREFIX, LabelManager
from helpers import gmail_err


def make_service(existing=()):
    svc = MagicMock()
    labels = svc.users.return_value.labels.return_value
    labels.list.return_value.execute.return_value = {"labels": [{"name": n, "id": i} for n, i in existing]}
    created = []

    def create(userId, body):
        created.append(body["name"])
        return MagicMock(execute=lambda: {"id": "NEW_" + body["name"], "name": body["name"]})
    labels.create.side_effect = create
    return svc, labels, created


def test_existing_label_is_reused_case_insensitively():
    svc, labels, created = make_service([("ai/finance", "L1")])
    assert LabelManager(svc).get_or_create("Finance") == "L1"
    assert created == []


def test_missing_label_is_created_once_and_remembered():
    svc, labels, created = make_service()
    lm = LabelManager(svc)
    assert lm.get_or_create("Travel") == "NEW_AI/Travel"
    assert lm.get_or_create("Travel") == "NEW_AI/Travel"
    assert created == ["AI/Travel"]
    body = labels.create.call_args_list[0].kwargs["body"]
    assert body["labelListVisibility"] == "labelShow" and body["messageListVisibility"] == "show"


def test_conflict_409_re_reads_labels_and_reuses_the_existing_one():
    svc, labels, _ = make_service()
    lm = LabelManager(svc)
    labels.create.side_effect = lambda userId, body: MagicMock(
        execute=MagicMock(side_effect=gmail_err(409)))
    labels.list.return_value.execute.return_value = {"labels": [{"name": "AI/Work", "id": "RACE1"}]}
    assert lm.get_or_create("Work") == "RACE1"


def test_conflict_that_does_not_resolve_is_raised():
    svc, labels, _ = make_service()
    lm = LabelManager(svc)
    labels.create.side_effect = lambda userId, body: MagicMock(execute=MagicMock(side_effect=gmail_err(409)))
    with pytest.raises(HttpError):
        lm.get_or_create("Work")


def test_other_gmail_errors_are_raised():
    svc, labels, _ = make_service()
    lm = LabelManager(svc)
    labels.create.side_effect = lambda userId, body: MagicMock(execute=MagicMock(side_effect=gmail_err(500)))
    with pytest.raises(HttpError):
        lm.get_or_create("Work")


def test_ai_categories_reads_only_our_labels():
    svc, *_ = make_service([("AI/Orders", "L1"), ("ai/Bills", "L2"), ("Work stuff", "L3"), ("INBOX", "INBOX")])
    lm = LabelManager(svc)
    assert lm.ai_categories(["INBOX", "L1", "L2", "L3", "UNKNOWN"]) == ["Orders", "Bills"]
    assert lm.has_ai_label(["L1"]) and not lm.has_ai_label(["L3", "INBOX"])
    assert PREFIX == "AI/"


def test_apply_adds_only_the_label_by_default():
    svc, *_ = make_service([("AI/Finance", "L1")])
    modify = svc.users.return_value.messages.return_value.modify
    LabelManager(svc).apply("m1", "Finance")
    assert modify.call_args.kwargs == {"userId": "me", "id": "m1", "body": {"addLabelIds": ["L1"]}}
    modify.return_value.execute.assert_called_once()


def test_apply_can_star_and_archive_in_one_call():
    svc, *_ = make_service([("AI/Finance", "L1")])
    modify = svc.users.return_value.messages.return_value.modify
    LabelManager(svc).apply("m1", "Finance", star=True, archive=True)
    assert modify.call_args.kwargs["body"] == {"addLabelIds": ["L1", "STARRED"], "removeLabelIds": ["INBOX"]}
    assert modify.call_count == 1
