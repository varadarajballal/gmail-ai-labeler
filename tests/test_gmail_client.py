import base64
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials

import app.gmail_client as gc
from app import token_store


def b64(text):
    return base64.urlsafe_b64encode(text.encode()).decode()


def test_decode_handles_missing_padding_and_unicode():
    assert gc._decode(b64("hello").rstrip("=")) == "hello"
    assert gc._decode(b64("नमस्ते ✅")) == "नमस्ते ✅"


def test_decode_replaces_invalid_bytes_instead_of_crashing():
    raw = base64.urlsafe_b64encode(b"ok \xff\xfe bytes").decode()
    assert gc._decode(raw).startswith("ok ")


def test_walk_parts_finds_leaves_in_nested_multipart():
    payload = {"mimeType": "multipart/mixed", "parts": [
        {"mimeType": "multipart/alternative", "parts": [
            {"mimeType": "text/plain", "body": {"data": b64("plain")}},
            {"mimeType": "text/html", "body": {"data": b64("<b>html</b>")}}]},
        {"mimeType": "application/pdf", "body": {"attachmentId": "A1"}},   # no inline data: skipped
    ]}
    assert list(gc._walk_parts(payload)) == [("text/plain", "plain"), ("text/html", "<b>html</b>")]


def test_walk_parts_single_part_message():
    assert list(gc._walk_parts({"mimeType": "text/plain", "body": {"data": b64("solo")}})) == [("text/plain", "solo")]
    assert list(gc._walk_parts({"mimeType": "text/plain", "body": {}})) == []


def _service_returning(message):
    svc = MagicMock()
    svc.users.return_value.messages.return_value.get.return_value.execute.return_value = message
    return svc


def test_get_message_extracts_headers_bodies_and_labels():
    svc = _service_returning({"labelIds": ["INBOX", "Label_9"], "payload": {
        "headers": [{"name": "From", "value": "Bob <bob@x.com>"}, {"name": "SUBJECT", "value": "Hi"}],
        "mimeType": "multipart/alternative", "parts": [
            {"mimeType": "text/plain", "body": {"data": b64("first plain")}},
            {"mimeType": "text/plain", "body": {"data": b64("second plain")}},
            {"mimeType": "text/html", "body": {"data": b64("<p>h</p>")}}]}})
    m = gc.get_message(svc, "abc")
    assert m == {"id": "abc", "from": "Bob <bob@x.com>", "subject": "Hi",
                 "label_ids": ["INBOX", "Label_9"], "plain": "first plain", "html": "<p>h</p>"}
    assert svc.users.return_value.messages.return_value.get.call_args.kwargs == {
        "userId": "me", "id": "abc", "format": "full"}


def test_get_message_tolerates_missing_headers():
    m = gc.get_message(_service_returning({"payload": {"headers": [], "mimeType": "text/plain", "body": {}}}), "x")
    assert (m["from"], m["subject"], m["label_ids"], m["plain"], m["html"]) == ("", "", [], "", "")


def test_list_message_ids_reads_only_the_inbox():
    svc = MagicMock()
    lst = svc.users.return_value.messages.return_value.list
    lst.return_value.execute.return_value = {"messages": [{"id": "a"}, {"id": "b"}]}
    assert gc.list_message_ids(svc, 7) == ["a", "b"]
    assert lst.call_args.kwargs == {"userId": "me", "maxResults": 7, "labelIds": ["INBOX"]}
    lst.return_value.execute.return_value = {}
    assert gc.list_message_ids(svc) == []


# ------------------------------------------------------------------ get_service / login flow
def token_info(expiry_delta=timedelta(days=30)):
    exp = (datetime.now(timezone.utc) + expiry_delta).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"token": "ACCESS", "refresh_token": "REFRESH", "client_id": "cid", "client_secret": "cs",
            "scopes": gc.SCOPES, "expiry": exp}


def test_valid_saved_token_is_used_without_any_login(monkeypatch):
    token_store.save(json.dumps(token_info()))
    monkeypatch.setattr(gc, "build", lambda *a, **k: "SERVICE")
    assert gc.get_service(interactive=False) == "SERVICE"


def test_no_saved_login_non_interactive_raises_instead_of_opening_a_browser(monkeypatch):
    flow = MagicMock()
    monkeypatch.setattr(gc.InstalledAppFlow, "from_client_secrets_file", flow)
    with pytest.raises(gc.AuthRequired):
        gc.get_service(interactive=False)
    flow.assert_not_called()


def test_incomplete_saved_token_counts_as_not_logged_in():
    token_store.save(json.dumps({"token": "only-this"}))
    with pytest.raises(gc.AuthRequired):
        gc.get_service(interactive=False)


def test_expired_token_is_refreshed(monkeypatch):
    token_store.save(json.dumps(token_info(timedelta(days=-1))))
    refreshed = []
    monkeypatch.setattr(Credentials, "refresh", lambda self, req: refreshed.append(True) or setattr(
        self, "token", "NEW") or setattr(self, "expiry", datetime.now() + timedelta(hours=1)))
    monkeypatch.setattr(gc, "build", lambda *a, **k: "SERVICE")
    assert gc.get_service(interactive=False) == "SERVICE" and refreshed


def test_revoked_token_unattended_requires_login(monkeypatch):
    token_store.save(json.dumps(token_info(timedelta(days=-1))))
    monkeypatch.setattr(Credentials, "refresh", lambda self, req: (_ for _ in ()).throw(RefreshError("invalid_grant")))
    with pytest.raises(gc.AuthRequired):
        gc.get_service(interactive=False)


def test_revoked_token_interactive_logs_in_again_and_saves_encrypted(monkeypatch):
    token_store.save(json.dumps(token_info(timedelta(days=-1))))
    monkeypatch.setattr(Credentials, "refresh", lambda self, req: (_ for _ in ()).throw(RefreshError("invalid_grant")))
    new_creds = MagicMock(valid=True)
    new_creds.to_json.return_value = json.dumps(token_info())
    flow = MagicMock()
    flow.run_local_server.return_value = new_creds
    monkeypatch.setattr(gc.InstalledAppFlow, "from_client_secrets_file", lambda *a, **k: flow)
    monkeypatch.setattr(gc, "build", lambda *a, **k: "SERVICE")
    assert gc.get_service(interactive=True) == "SERVICE"
    flow.run_local_server.assert_called_once_with(port=0)
    assert token_store.load()["refresh_token"] == "REFRESH"
