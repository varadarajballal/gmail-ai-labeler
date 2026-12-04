import json
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import app.api as api
from app.config import settings
from app.db import SessionLocal
from app.gmail_client import AuthRequired
from app.models import EmailLog, RetryItem
from conftest import TEST_API_KEY

H = {"X-API-Key": TEST_API_KEY}


@pytest.fixture
def client():
    return TestClient(api.app)


@pytest.fixture
def seeded():
    now = datetime.now(timezone.utc)
    with SessionLocal() as s:
        for i in range(60):
            s.add(EmailLog(message_id=f"m{i}", sender=f"s{i}@x.com", subject=f"subject {i}",
                           category="Finance" if i % 2 else "Promotions", confidence=0.9,
                           status="needs_review" if i < 5 else "labelled", action_taken="label_applied",
                           source="llm", processed_at=now - timedelta(minutes=60 - i)))
        s.add(RetryItem(message_id="r1", attempts=1, status="pending"))
        s.add(RetryItem(message_id="r2", attempts=2, status="done"))
        s.commit()


def test_health_is_public_and_minimal(client, seeded):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok" and r.json()["database"] == "ok" and r.json()["scheduler"] == "disabled"
    assert "subject" not in r.text and "total" not in r.text


def test_health_reports_a_broken_database(client, monkeypatch):
    class Broken:
        def __enter__(self):
            raise RuntimeError("db down")

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(api, "SessionLocal", lambda: Broken())
    r = client.get("/health")
    assert r.status_code == 503 and r.json()["status"] == "degraded"


@pytest.mark.parametrize("path", ["/stats", "/logs"])
def test_protected_get_endpoints_need_the_right_key(client, path):
    assert client.get(path).status_code == 401
    for bad in ("wrong", TEST_API_KEY[:-1], TEST_API_KEY + "x"):
        assert client.get(path, headers={"X-API-Key": bad}).status_code == 401
    assert client.get(path, headers=H).status_code == 200


def test_sync_needs_the_key_and_only_accepts_post(client):
    assert client.post("/sync").status_code == 401
    assert client.post("/sync", headers={"X-API-Key": "no"}).status_code == 401
    assert client.get("/sync", headers=H).status_code == 405


def test_unusable_server_key_answers_503(client, monkeypatch):
    for bad in ("", "short"):
        monkeypatch.setattr(settings, "api_key", bad)
        assert client.get("/stats", headers={"X-API-Key": bad}).status_code == 503


def test_stats_numbers_and_no_secrets(client, seeded):
    r = client.get("/stats", headers=H).json()
    assert r["total_emails"] == 60 and r["by_status"] == {"labelled": 55, "needs_review": 5}
    assert r["by_category"] == {"Promotions": 30, "Finance": 30}
    assert r["retry_queue"] == {"pending": 1, "done": 1} and r["last_processed_at"].endswith("+00:00")
    assert r["settings"]["enable_archive"] is False
    assert TEST_API_KEY not in json.dumps(r)


def test_stats_on_an_empty_database(client):
    r = client.get("/stats", headers=H).json()
    assert r["total_emails"] == 0 and r["last_processed_at"] is None


def test_logs_newest_first_with_paging_and_filters(client, seeded):
    rows = client.get("/logs", headers=H).json()
    assert len(rows) == 50 and rows[0]["message_id"] == "m59" and rows[-1]["message_id"] == "m10"
    assert set(rows[0]) == {"id", "message_id", "processed_at", "sender", "subject", "category",
                            "confidence", "status", "action_taken", "source", "error"}
    page = client.get("/logs?limit=5&offset=5", headers=H).json()
    assert len(page) == 5 and page[0]["message_id"] == "m54"
    nr = client.get("/logs?status=needs_review&limit=200", headers=H).json()
    assert len(nr) == 5 and all(x["status"] == "needs_review" for x in nr)
    assert len(client.get("/logs?category=Finance&limit=200", headers=H).json()) == 30


@pytest.mark.parametrize("bad", ["limit=0", "limit=201", "offset=-1", "limit=abc"])
def test_logs_rejects_bad_parameters(client, bad):
    assert client.get(f"/logs?{bad}", headers=H).status_code == 422


def test_sync_runs_a_pass_and_is_never_interactive(client, monkeypatch):
    calls = []
    monkeypatch.setattr(api, "run_once", lambda dry_run=False, interactive=False: calls.append((dry_run, interactive)) or {"labelled": 2, "busy": False})
    r = client.post("/sync", headers=H)
    assert r.status_code == 200 and r.json() == {"dry_run": False, "counts": {"labelled": 2, "busy": False}}
    client.post("/sync?dry_run=true", headers=H)
    assert calls == [(False, False), (True, False)]


def test_sync_answers_409_when_busy_and_503_when_login_expired(client, monkeypatch):
    monkeypatch.setattr(api, "run_once", lambda **k: {"busy": True})
    assert client.post("/sync", headers=H).status_code == 409

    def expired(**k):
        raise AuthRequired("Gmail login missing or expired. Run: python login.py")
    monkeypatch.setattr(api, "run_once", expired)
    r = client.post("/sync", headers=H)
    assert r.status_code == 503 and "login" in r.json()["detail"]


def test_scheduler_starts_with_the_api_and_stops_with_it(monkeypatch):
    from app.pipeline import _new_counts
    monkeypatch.setattr(settings, "run_scheduler", True)
    monkeypatch.setattr("app.scheduler.run_once", lambda **k: _new_counts())
    with TestClient(api.app) as c:
        sch = api.app.state.scheduler
        assert sch is not None and sch.running
        assert c.get("/health").json()["scheduler"] == "running"
    time.sleep(0.3)
    assert not sch.running


def test_startup_warns_about_missing_secrets(monkeypatch, caplog):
    monkeypatch.setattr(settings, "api_key", "")
    monkeypatch.setattr(settings, "token_encryption_key", "")
    with TestClient(api.app):
        pass
    assert "API_KEY is missing" in caplog.text and "TOKEN_ENCRYPTION_KEY is not set" in caplog.text


def test_iso_helper_treats_naive_times_as_utc():
    assert api._iso(None) is None
    assert api._iso(datetime(2026, 1, 1, 12, 0)) == "2026-01-01T12:00:00+00:00"


def test_sync_reports_unexpected_failures_as_502_without_details(client, monkeypatch):
    def boom(**kw):
        raise RuntimeError("secret internal detail")
    monkeypatch.setattr(api, "run_once", boom)
    r = client.post("/sync", headers=H)
    assert r.status_code == 502 and "secret internal detail" not in r.text
