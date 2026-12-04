"""Week 11: settings and behaviour needed to run on a cloud host."""
import base64
import json

import pytest
from fastapi.testclient import TestClient

import app.api as api
import app.ratelimit as ratelimit
from app import token_store
from app.config import Settings, settings
from conftest import TEST_API_KEY

H = {"X-API-Key": TEST_API_KEY}
TOKEN = {"token": "T", "refresh_token": "REFRESH-SECRET", "client_id": "c", "client_secret": "s"}


# ---------- PORT ----------

def test_port_variable_from_the_host_is_used(monkeypatch):
    monkeypatch.setenv("PORT", "10000")
    monkeypatch.delenv("API_PORT", raising=False)
    assert Settings().api_port == 10000


def test_api_port_still_works_and_default_is_8000(monkeypatch):
    monkeypatch.delenv("PORT", raising=False)
    monkeypatch.delenv("API_PORT", raising=False)
    assert Settings(_env_file=None).api_port == 8000
    monkeypatch.setenv("API_PORT", "9001")
    assert Settings().api_port == 9001


# ---------- token restored from a secret ----------

def _secret():
    token_store.save(json.dumps(TOKEN))
    data = open("token.enc", "rb").read()
    import os
    os.remove("token.enc")
    return base64.b64encode(data).decode()


def test_token_is_restored_from_the_secret_and_works(monkeypatch):
    monkeypatch.setattr(settings, "token_enc_b64", _secret())
    assert token_store.restore_from_env() is True
    assert token_store.load() == TOKEN


def test_restore_does_nothing_without_a_secret():
    assert token_store.restore_from_env() is False
    assert token_store.load() is None


def test_restore_never_overwrites_a_token_already_on_disk(monkeypatch):
    token_store.save(json.dumps(TOKEN))
    before = open("token.enc", "rb").read()
    monkeypatch.setattr(settings, "token_enc_b64", base64.b64encode(b"other").decode())
    assert token_store.restore_from_env() is False
    assert open("token.enc", "rb").read() == before


@pytest.mark.parametrize("bad", ["not base64 !!!", "   "])
def test_restore_ignores_a_bad_secret(monkeypatch, bad):
    monkeypatch.setattr(settings, "token_enc_b64", bad)
    assert token_store.restore_from_env() is False
    assert token_store.load() is None


def test_restore_ignores_an_empty_decoded_secret(monkeypatch):
    monkeypatch.setattr(settings, "token_enc_b64", "====")
    assert token_store.restore_from_env() is False


def test_api_start_restores_the_token(monkeypatch):
    monkeypatch.setattr(settings, "token_enc_b64", _secret())
    with TestClient(api.app):
        pass
    assert token_store.load() == TOKEN


# ---------- rate limiting ----------

class FakeClock:
    now = 1000.0

    def __call__(self):
        return self.now


def test_limiter_blocks_after_the_limit_and_recovers():
    clock = FakeClock()
    rl = ratelimit.RateLimiter("t", lambda: 3, window=60, clock=clock)
    assert [rl.check("a") for _ in range(3)] == [0, 0, 0]
    wait = rl.check("a")
    assert 1 <= wait <= 61
    assert rl.check("b") == 0                  # another client is not affected
    clock.now += 61
    assert rl.check("a") == 0                  # the window has passed


def test_limiter_with_limit_zero_is_off():
    rl = ratelimit.RateLimiter("t", lambda: 0)
    assert all(rl.check("a") == 0 for _ in range(500))


def test_limiter_forgets_quiet_clients():
    clock = FakeClock()
    rl = ratelimit.RateLimiter("t", lambda: 5, window=60, clock=clock)
    for i in range(1100):
        rl.check(f"c{i}")
    clock.now += 120
    rl.check("new")
    assert len(rl._hits) < 1100


def test_api_answers_429_with_retry_after(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_per_minute", 3)
    c = TestClient(api.app)
    assert [c.get("/stats", headers=H).status_code for _ in range(3)] == [200, 200, 200]
    r = c.get("/stats", headers=H)
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1


def test_wrong_keys_are_limited_too(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_per_minute", 2)
    c = TestClient(api.app)
    codes = [c.get("/stats", headers={"X-API-Key": "wrong-key-0123456789"}).status_code for _ in range(4)]
    assert codes == [401, 401, 429, 429]


def test_sync_has_its_own_stricter_limit(monkeypatch):
    monkeypatch.setattr(settings, "sync_limit_per_minute", 2)
    monkeypatch.setattr(api, "run_once", lambda **kw: {"busy": False})
    c = TestClient(api.app)
    assert [c.post("/sync", headers=H).status_code for _ in range(3)] == [200, 200, 429]
    assert c.get("/stats", headers=H).status_code == 200    # other endpoints still fine


def test_health_is_limited_at_double_the_rate(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_per_minute", 2)
    c = TestClient(api.app)
    assert [c.get("/health").status_code for _ in range(5)] == [200, 200, 200, 200, 429]
