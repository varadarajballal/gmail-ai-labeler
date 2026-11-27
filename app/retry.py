"""Retry rules: how long to wait, and what kind of failure each error is."""
import random
from datetime import datetime, timezone

import groq
from googleapiclient.errors import HttpError

from .classifier import ClassificationError, ConfigurationError


def utcnow():
    """Current UTC time without timezone info (the form stored in SQLite)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def backoff_seconds(attempts, base, max_delay, jitter=True):
    """Exponential backoff: attempt 1 waits base, 2 waits 2*base, 3 waits 4*base ... up to max_delay.

    Jitter (+/-10%) spreads retries out so many failed emails do not all hit the API at the
    same second.
    """
    delay = min(base * (2 ** (attempts - 1)), max_delay)
    if jitter:
        delay *= random.uniform(0.9, 1.1)
    return delay


def _retry_after(exc):
    """Seconds the service asked us to wait (Retry-After header), or None."""
    headers = None
    response = getattr(exc, "response", None)      # Groq / httpx errors
    if response is not None:
        headers = getattr(response, "headers", None)
    if headers is None:
        headers = getattr(exc, "resp", None)       # Google API errors
    if headers is None:
        return None
    try:
        return float(headers.get("retry-after"))
    except (TypeError, ValueError):
        return None


def classify_error(exc):
    """Decide what to do about a failure. Returns (kind, retry_after_seconds).

    rate_limit : the service says slow down -> pause the whole poll, do not blame the email
    retry      : temporary problem (network, server error, bad AI answer) -> retry with backoff
    permanent  : this one email can never work (e.g. deleted, rejected) -> give up on it
    fatal      : our setup is wrong (bad API key, no permission) -> stop and tell a human
    """
    if isinstance(exc, ConfigurationError):
        return "fatal", None
    if isinstance(exc, ClassificationError):
        return "retry", None                       # the AI may answer correctly next time
    if isinstance(exc, groq.RateLimitError):
        return "rate_limit", _retry_after(exc)
    if isinstance(exc, (groq.AuthenticationError, groq.PermissionDeniedError, groq.NotFoundError)):
        return "fatal", None                       # wrong key / no access / model does not exist
    if isinstance(exc, (groq.BadRequestError, groq.UnprocessableEntityError)):
        return "permanent", None
    if isinstance(exc, (groq.APIConnectionError, groq.InternalServerError)):
        return "retry", None                       # includes timeouts
    if isinstance(exc, HttpError):                 # Gmail
        status = exc.resp.status
        if status == 429 or (status == 403 and "ratelimit" in str(exc).lower()):
            return "rate_limit", _retry_after(exc)
        if status >= 500:
            return "retry", None
        if status == 404:
            return "permanent", None               # the email was deleted
        return "fatal", None                       # 400 / 401 / 403: permission or request problem
    return "retry", None                           # unknown error: retry, attempts are capped
