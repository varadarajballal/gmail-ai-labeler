import pytest
from fastapi import HTTPException

from app.config import settings
from app.security import require_api_key
from conftest import TEST_API_KEY


def test_correct_key_passes():
    assert require_api_key(TEST_API_KEY) is None


@pytest.mark.parametrize("supplied", [None, "", "wrong", TEST_API_KEY[:-1], TEST_API_KEY + "x", TEST_API_KEY.upper()])
def test_wrong_or_missing_key_is_rejected(supplied):
    with pytest.raises(HTTPException) as e:
        require_api_key(supplied)
    assert e.value.status_code == 401


@pytest.mark.parametrize("configured", ["", "short", "x" * 15])
def test_unusable_server_key_locks_everyone_out(monkeypatch, configured):
    monkeypatch.setattr(settings, "api_key", configured)
    with pytest.raises(HTTPException) as e:
        require_api_key(configured)          # even supplying the "right" short key must fail
    assert e.value.status_code == 503
