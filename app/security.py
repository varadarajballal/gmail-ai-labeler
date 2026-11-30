"""Week 8: API-key protection for the HTTP endpoints.

Callers send the key in a header:   X-API-Key: <your key>
"""
import secrets

from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader

from .config import settings

MIN_KEY_LENGTH = 16

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_api_key(supplied: str | None = Security(api_key_header)):
    expected = settings.api_key
    # Fail closed: with no usable key configured NOBODY gets in (never "open by default").
    if len(expected) < MIN_KEY_LENGTH:
        raise HTTPException(status_code=503,
                            detail="API_KEY is not configured (or shorter than 16 characters)")
    # compare_digest takes the same time however many characters match, so the key cannot be
    # guessed one character at a time by measuring response times.
    if supplied is None or not secrets.compare_digest(supplied.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Invalid or missing API key",
                            headers={"WWW-Authenticate": "ApiKey"})
