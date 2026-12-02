"""Small helpers shared by the tests: a fake Gmail + AI, and builders for realistic errors."""
from unittest.mock import MagicMock, patch

import groq
import httplib2
import httpx
from googleapiclient.errors import HttpError

import app.pipeline as pl
import app.repository as repo
from app.db import SessionLocal

REQ = httpx.Request("POST", "https://api.groq.com/x")


def groq_err(cls, status, **headers):
    return cls("simulated", response=httpx.Response(status, headers=headers, request=REQ), body=None)


def gmail_err(status, **headers):
    return HttpError(httplib2.Response({"status": status, **headers}), b'{"error": "simulated"}')


def msg(mid, subject="Test mail", sender="x@y.com", plain="hello", html="", label_ids=None):
    return {"id": mid, "from": sender, "subject": subject, "plain": plain, "html": html,
            "label_ids": label_ids or ["INBOX"]}


def raising(*effects):
    """An AI function that raises/returns the given outcomes one by one, then keeps succeeding."""
    queue = list(effects)

    def fn(sender, subject, body):
        if queue:
            e = queue.pop(0)
            if isinstance(e, Exception):
                raise e
            return e
        return ("Finance", 0.9)
    return fn


def answering(category, conf):
    return lambda s, sub, b: (category, conf)


def retry_row(mid):
    with SessionLocal() as s:
        return repo.get_retry(s, mid)


def log_row(mid):
    with SessionLocal() as s:
        return repo.get_log(s, mid)


class Env:
    """A fake Gmail account plus a fake AI. poll(t) runs one pipeline pass at fake time t seconds."""

    def __init__(self, messages, clock, ai=None):
        self.clock = clock
        self.messages = {m["id"]: m for m in messages}
        self.order = [m["id"] for m in messages]
        self.ai = ai if ai is not None else answering("Finance", 0.9)
        self.get_calls, self.ai_calls, self.service_calls = [], 0, 0
        self.get_errors = {}
        self.svc = MagicMock()
        labels = self.svc.users.return_value.labels.return_value
        labels.list.return_value.execute.return_value = {"labels": [{"name": "INBOX", "id": "INBOX"}]}
        labels.create.side_effect = lambda userId, body: MagicMock(
            execute=lambda: {"id": "ID_" + body["name"], "name": body["name"]})
        self.labels = labels
        self.modify = self.svc.users.return_value.messages.return_value.modify

    def _get(self, svc, mid):
        self.get_calls.append(mid)
        if mid in self.get_errors:
            raise self.get_errors[mid]
        return self.messages[mid]

    def _ai(self, sender, subject, body):
        self.ai_calls += 1
        return self.ai(sender, subject, body)

    def poll(self, t, ids="all", dry_run=False):
        self.clock.at(t)
        listed = self.order if ids == "all" else ids
        self.get_calls.clear()
        with patch.object(pl, "get_service", return_value=self.svc) as gs, \
             patch.object(pl, "list_message_ids", return_value=list(listed)), \
             patch.object(pl, "get_message", self._get), \
             patch.object(pl, "classify", self._ai):
            counts = pl.run_once(dry_run=dry_run)
        self.service_calls = gs.call_count
        return counts

    @property
    def last_body(self):
        return self.modify.call_args.kwargs["body"]

    @property
    def created_label_names(self):
        return [c.kwargs["body"]["name"] for c in self.labels.create.call_args_list]
