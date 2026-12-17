"""A test client for the API on the test database, with fake agents instead of Claude."""

from collections.abc import Iterator

from api.deps import agents, app_db, read_db
from api.main import create_app
from db.models import AgentRun, AuditEvent, Decision, RefundRequest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete
from sqlalchemy.orm import Session

from tests.fakes import FakeAgent


def clean_app_tables(app_db_engine: Engine) -> None:
    """API tests start with no runs, decisions, refunds or audit events."""
    with Session(app_db_engine) as session:
        for table in (AuditEvent, RefundRequest, Decision, AgentRun):
            session.execute(delete(table))
        session.commit()


def api_client(
    app_db_engine: Engine, agent_db_engine: Engine, classifier: FakeAgent, writer: FakeAgent
) -> Iterator[TestClient]:
    app = create_app()

    def test_app_db() -> Iterator[Session]:
        with Session(app_db_engine) as session:
            yield session

    def test_read_db() -> Iterator[Session]:
        with Session(agent_db_engine) as session:
            yield session

    app.dependency_overrides[app_db] = test_app_db
    app.dependency_overrides[read_db] = test_read_db
    app.dependency_overrides[agents] = lambda: (classifier, writer)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client
