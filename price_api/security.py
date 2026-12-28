import hmac
import os
import time
from collections import defaultdict, deque

from fastapi import Header, HTTPException

WINDOW_SECONDS = 60
DEFAULT_RATE_LIMIT = 15

_calls: dict[str, deque] = defaultdict(deque)


def require_api_key(x_api_key: str = Header(default="")) -> None:
    expected = os.getenv("SERVICE_API_KEY", "")
    if not expected:
        raise HTTPException(503, "SERVICE_API_KEY is not configured on the server.")
    if not hmac.compare_digest(x_api_key.encode(), expected.encode()):
        raise HTTPException(401, "Missing or invalid X-API-Key header.")

    # Held in process memory, so each gunicorn worker enforces its own window.
    limit = int(os.getenv("RATE_LIMIT_PER_MINUTE", DEFAULT_RATE_LIMIT))
    now = time.monotonic()
    calls = _calls[x_api_key]
    while calls and now - calls[0] >= WINDOW_SECONDS:
        calls.popleft()
    if len(calls) >= limit:
        raise HTTPException(429, "Rate limit exceeded.")
    calls.append(now)
