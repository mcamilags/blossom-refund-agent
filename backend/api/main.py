"""The FastAPI app: routes, friendly errors, rate limit and start-up clean-up.

Every error is JSON {"error": "..."} in plain words Luis can read. Unexpected failures are
logged with their stack trace and answered with a generic sentence, never the trace.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from http import HTTPStatus

from agents.flow import fail_stale_runs
from db.config import get_settings
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from starlette.exceptions import HTTPException

from api import cases, decisions
from api.deps import AppDb, app_db
from api.observability import setup_logging, with_request_id
from api.ratelimit import RateLimit

log = logging.getLogger(__name__)

CRASH = "Something went wrong on our side. Try again in a moment."
BUSY = "We're busy right now. Try again in a moment."
UNREACHABLE = "We can't reach our records right now. Try again in a moment."
# Messages for the errors FastAPI raises itself, with its English default detail.
DEFAULTS = {
    404: "We couldn't find that.",
    405: "That action isn't allowed here.",
}


def create_app(requests_per_minute: int | None = None) -> FastAPI:
    setup_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        _end_runs_cut_short(app)
        yield

    app = FastAPI(title="Blossom fee refunds", lifespan=lifespan)
    limit = requests_per_minute or get_settings().api_requests_per_minute
    app.middleware("http")(RateLimit(limit))
    app.middleware("http")(with_request_id)  # added last, so it runs first: 429s get an id too

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        detail = error.detail
        if detail == HTTPStatus(error.status_code).phrase:  # FastAPI's own, e.g. "Not Found"
            detail = DEFAULTS.get(error.status_code, CRASH)
        return JSONResponse({"error": detail}, error.status_code, headers=error.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, error: RequestValidationError) -> JSONResponse:
        first = error.errors()[0]
        # Skip the location's kind and any number: in a JSON error it's a character position.
        skip = ("body", "header", "path", "query")
        field = ".".join(str(p) for p in first["loc"] if p not in skip and not isinstance(p, int))
        return JSONResponse({"error": f"Check {field or 'the request'}: {first['msg']}."}, 422)

    @app.exception_handler(PoolTimeout)
    async def busy(request: Request, error: PoolTimeout) -> JSONResponse:
        log.warning("No free database connection on %s %s", request.method, request.url.path)
        return JSONResponse({"error": BUSY}, 503, headers={"Retry-After": "5"})

    @app.exception_handler(OperationalError)
    async def unreachable(request: Request, error: OperationalError) -> JSONResponse:
        # Connection refused or dropped, or a statement timeout: transient, so 503, not 500.
        log.warning("Database unavailable on %s %s", request.method, request.url.path)
        return JSONResponse({"error": UNREACHABLE}, 503, headers={"Retry-After": "5"})

    @app.exception_handler(Exception)
    async def crash(request: Request, error: Exception) -> JSONResponse:
        log.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse({"error": CRASH}, 500)

    app.include_router(cases.router)
    app.include_router(decisions.router)

    @app.get("/health")
    def health(db: AppDb) -> JSONResponse:
        try:
            db.execute(text("SELECT 1"))
        except SQLAlchemyError:
            error = "The database isn't reachable."
            return JSONResponse({"status": "unavailable", "error": error}, 503)
        return JSONResponse({"status": "ok"})

    return app


def _end_runs_cut_short(app: FastAPI) -> None:
    """Fail runs a restart left "running". Never stops the API from starting."""
    sessions = app.dependency_overrides.get(app_db, app_db)()
    try:
        ended = fail_stale_runs(next(sessions))
        if ended:
            log.warning("Ended %d agent runs a restart cut short", ended)
    except SQLAlchemyError as error:
        log.warning("Couldn't check for unfinished runs: %s", type(error).__name__)
    finally:
        sessions.close()


app = create_app()
