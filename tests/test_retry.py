import groq
import pytest

from app.classifier import ClassificationError, ConfigurationError
from app.retry import backoff_seconds, classify_error, utcnow
from helpers import REQ, gmail_err, groq_err


def test_backoff_doubles_then_caps():
    assert [backoff_seconds(n, 60, 3600, jitter=False) for n in range(1, 8)] == [60, 120, 240, 480, 960, 1920, 3600]


def test_jitter_stays_within_ten_percent():
    for _ in range(300):
        assert 54 <= backoff_seconds(1, 60, 3600) <= 66


def test_utcnow_has_no_timezone():
    assert utcnow().tzinfo is None


@pytest.mark.parametrize("exc,expected", [
    (groq_err(groq.RateLimitError, 429, **{"retry-after": "12"}), ("rate_limit", 12.0)),
    (groq_err(groq.RateLimitError, 429), ("rate_limit", None)),
    (groq_err(groq.RateLimitError, 429, **{"retry-after": "soon"}), ("rate_limit", None)),
    (groq.APIConnectionError(request=REQ), ("retry", None)),
    (groq.APITimeoutError(request=REQ), ("retry", None)),
    (groq_err(groq.InternalServerError, 500), ("retry", None)),
    (groq_err(groq.AuthenticationError, 401), ("fatal", None)),
    (groq_err(groq.PermissionDeniedError, 403), ("fatal", None)),
    (groq_err(groq.NotFoundError, 404), ("fatal", None)),
    (groq_err(groq.BadRequestError, 400), ("permanent", None)),
    (groq_err(groq.UnprocessableEntityError, 422), ("permanent", None)),
    (ClassificationError("x"), ("retry", None)),
    (ConfigurationError("x"), ("fatal", None)),
    (gmail_err(429, **{"retry-after": "5"}), ("rate_limit", 5.0)),
    (gmail_err(403), ("fatal", None)),
    (gmail_err(500), ("retry", None)),
    (gmail_err(503), ("retry", None)),
    (gmail_err(404), ("permanent", None)),
    (gmail_err(401), ("fatal", None)),
    (gmail_err(400), ("fatal", None)),
    (RuntimeError("???"), ("retry", None)),
])
def test_every_error_type_maps_to_the_right_action(exc, expected):
    assert classify_error(exc) == expected
