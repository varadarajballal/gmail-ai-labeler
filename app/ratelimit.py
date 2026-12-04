"""Week 11: a small request limiter, so a public API cannot be hammered.

Why: once the API is on the internet anyone can send requests. The API key already stops them
from reading data, but without a limit they could still flood the service, fill the logs or use
up the free AI quota by pressing POST /sync again and again.

How: keep the times of each client's recent requests; if there are already `limit` of them in the
last `window` seconds, answer 429 Too Many Requests with a Retry-After header.
Everything is in memory (single worker), so a restart simply starts the counts again.
Behind a cloud proxy every request can look like it comes from the proxy, which makes this one
shared limit for everybody. That is the safe direction (stricter, never looser).
"""
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from .config import settings

_ALL = []


class RateLimiter:
    def __init__(self, name, limit_getter, window=60.0, clock=time.monotonic):
        self.name, self._limit, self.window, self._clock = name, limit_getter, window, clock
        self._hits = defaultdict(deque)
        _ALL.append(self)

    def reset(self):
        self._hits.clear()

    def check(self, key):
        """Return 0 if the request is allowed (and count it), else the seconds to wait."""
        limit = self._limit()
        if limit <= 0:
            return 0
        now = self._clock()
        hits = self._hits[key]
        while hits and now - hits[0] >= self.window:
            hits.popleft()
        if len(hits) >= limit:
            return max(1, int(self.window - (now - hits[0])) + 1)
        hits.append(now)
        if len(self._hits) > 1000:  # forget clients that have gone quiet
            for k in [k for k, v in self._hits.items() if not v or now - v[-1] >= self.window]:
                del self._hits[k]
        return 0

    def dependency(self):
        def limit_requests(request: Request):
            key = request.client.host if request.client else "unknown"
            wait = self.check(key)
            if wait:
                raise HTTPException(status_code=429, detail="Too many requests, slow down",
                                    headers={"Retry-After": str(wait)})
        return limit_requests


def reset_all():
    for limiter in _ALL:
        limiter.reset()


general = RateLimiter("general", lambda: settings.rate_limit_per_minute)
public = RateLimiter("public", lambda: settings.rate_limit_per_minute * 2)
sync = RateLimiter("sync", lambda: settings.sync_limit_per_minute)
