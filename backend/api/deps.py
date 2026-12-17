"""Database sessions for the endpoints. Tests swap them for the test database."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Annotated

from agents.llm import StructuredAgent
from db.session import agent_session, app_engine
from fastapi import Depends, FastAPI, Path
from sqlalchemy.orm import Session


def app_db() -> Iterator[Session]:
    """The app's own user: reads cases, writes runs, decisions, refunds and the audit log."""
    with Session(app_engine()) as session:
        yield session


def read_db() -> Iterator[Session]:
    """The agent's read-only user. The agent flow only ever gets this one."""
    with agent_session() as session:
        yield session


# A conversation id as Postgres stores it (integer): anything else is bad input, never a crash.
CaseId = Annotated[int, Path(ge=1, le=2_147_483_647)]
AppDb = Annotated[Session, Depends(app_db)]
ReadDb = Annotated[Session, Depends(read_db)]


def agents() -> tuple[StructuredAgent | None, StructuredAgent | None]:
    """(classifier, writer). None means the real models from .env; tests pass fakes."""
    return None, None


Agents = Annotated[tuple[StructuredAgent | None, StructuredAgent | None], Depends(agents)]


@contextmanager
def open_session(app: FastAPI, dependency: Callable[[], Iterator[Session]]) -> Iterator[Session]:
    """A session outside a request (a background task), honouring test overrides."""
    sessions = app.dependency_overrides.get(dependency, dependency)()
    try:
        yield next(sessions)
    finally:
        sessions.close()
