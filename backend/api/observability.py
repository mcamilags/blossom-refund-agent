"""Structured logs with a request id: one JSON object per line, ready for CloudWatch Logs Insights.

Every request gets an id (the caller's X-Request-ID when it's well formed, otherwise a new one),
echoed in the response and attached to every log line written while handling it, the agent run it
starts included. Lines carry ids, timings and token counts, never message text or account data.
"""

import json
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from datetime import UTC, datetime

from fastapi import Request, Response

request_id: ContextVar[str] = ContextVar("request_id", default="-")

# Extra fields a log call may attach with `extra={...}`; anything else stays out of the line.
FIELDS = ("method", "path", "status", "ms", "run_id", "step", "model_id", "latency_ms",
          "input_tokens", "output_tokens", "state")  # fmt: skip
_WELL_FORMED = re.compile(r"[A-Za-z0-9._-]{1,64}")

log = logging.getLogger("api.requests")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line = {
            "at": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": request_id.get(),
        }
        line |= {key: getattr(record, key) for key in FIELDS if hasattr(record, key)}
        if record.exc_info and record.exc_info[0]:
            # The type only: exception messages can carry SQL parameters or member text.
            # shortcut: no stack trace in the line, ship tracebacks to an error tracker (Sentry).
            line["error"] = record.exc_info[0].__name__
        return json.dumps(line, default=str)


def setup_logging(level: int = logging.INFO) -> None:
    """JSON lines on stderr for the app's loggers. Safe to call more than once."""
    root = logging.getLogger()
    if any(isinstance(h.formatter, JsonFormatter) for h in root.handlers):
        return
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    root.setLevel(level)


async def with_request_id(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    given = request.headers.get("X-Request-ID", "")
    rid = given if _WELL_FORMED.fullmatch(given) else uuid.uuid4().hex
    token = request_id.set(rid)
    started = time.perf_counter()
    try:
        response = await call_next(request)
        ms = int((time.perf_counter() - started) * 1000)
        response.headers["X-Request-ID"] = rid
        fields = {"method": request.method, "path": request.url.path,
                  "status": response.status_code, "ms": ms}  # fmt: skip
        log.info("request", extra=fields)
        return response
    finally:
        request_id.reset(token)
