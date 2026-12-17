"""A per-client rate limit: a token bucket in memory.

Each client IP gets `per_minute` tokens that refill continuously; a request takes one. In
memory is enough for one API process (the brief's single `docker compose up`).
"""

import math
import time
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse

TOO_MANY = "Too many requests at once. Wait a moment and try again."


class RateLimit:
    def __init__(self, per_minute: int) -> None:
        self.capacity = float(per_minute)
        self.per_second = per_minute / 60
        self.buckets: dict[str, tuple[float, float]] = {}  # ip -> (tokens, last seen)

    async def __call__(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        ip = request.client.host if request.client else "unknown"
        now = time.monotonic()
        tokens, last = self.buckets.get(ip, (self.capacity, now))
        tokens = min(self.capacity, tokens + (now - last) * self.per_second)
        if tokens < 1:
            self.buckets[ip] = (tokens, now)
            wait = math.ceil((1 - tokens) / self.per_second)
            return JSONResponse({"error": TOO_MANY}, 429, headers={"Retry-After": str(wait)})
        self.buckets[ip] = (tokens - 1, now)
        return await call_next(request)
