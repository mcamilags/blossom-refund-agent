"""POST /cases/{id}/run: answers at once, runs the flow in the background, one run at a time."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from agents import flow
from agents.flow import start_run
from api import cases
from db.models import AgentRun, AuditEvent, Decision
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeout
from sqlalchemy.orm import Session

from tests.api.api_client import api_client, clean_app_tables
from tests.fakes import DRAFT, REFUND_EN, FakeAgent


@pytest.fixture
def classifier() -> FakeAgent:
    return FakeAgent(REFUND_EN)


@pytest.fixture
def client(
    app_db: Engine, agent_db: Engine, seeded: dict[str, int], classifier: FakeAgent
) -> Iterator[TestClient]:
    clean_app_tables(app_db)
    yield from api_client(app_db, agent_db, classifier, FakeAgent(DRAFT))


def runs(app_db: Engine, case: int) -> list[AgentRun]:
    with Session(app_db) as session:
        query = select(AgentRun).where(AgentRun.conversation_id == case)
        return list(session.scalars(query))


def test_run_answers_at_once_and_the_case_fills_in(client: TestClient) -> None:
    response = client.post("/cases/5012/run")
    assert response.status_code == 202
    started = response.json()
    assert (started["state"], started["run"]["state"]) == ("running", "running")
    assert [s["state"] for s in started["run"]["steps"]] == ["waiting"] * 3

    # The test client finishes background tasks before returning, so the run is done now.
    case = client.get("/cases/5012").json()
    assert (case["state"], case["verdict"], case["run"]["state"]) == ("ready", "exception", "done")
    assert started["run"].get("cost") is None  # not known until the run ends
    assert 0 < case["run"]["cost"] < 0.01  # Haiku and Sonnet tokens at list price


def test_a_second_run_while_one_is_going_returns_the_same_run(
    client: TestClient, app_db: Engine, classifier: FakeAgent
) -> None:
    with Session(app_db) as session:
        going, _ = start_run(session, 5012)
        going_id = going.id
    response = client.post("/cases/5012/run")
    assert response.status_code == 202
    assert response.json()["run"]["state"] == "running"
    assert [run.id for run in runs(app_db, 5012)] == [going_id]  # no second run
    assert classifier.prompts == []  # and the agent wasn't called again


def test_a_decided_case_is_not_run_again(client: TestClient, app_db: Engine) -> None:
    with Session(app_db) as session:
        session.add(
            Decision(
                conversation_id=5012,
                idempotency_key="already-decided-1",
                action="reject",
                reply="Hi, we can't refund this fee.",
                decided_by="Luis",
            )
        )
        session.commit()
    response = client.post("/cases/5012/run")
    assert response.status_code == 409
    assert response.json() == {"error": "This case is already decided."}
    assert runs(app_db, 5012) == []


def test_running_an_unknown_case_is_a_404(client: TestClient) -> None:
    response = client.post("/cases/999999/run")
    assert (response.status_code, response.json()) == (404, {"error": "This case doesn't exist."})


def test_who_started_a_run_and_how_it_ended_are_audited(client: TestClient, app_db: Engine) -> None:
    client.post("/cases/5012/run")
    with Session(app_db) as session:
        events = session.execute(
            select(AuditEvent.actor, AuditEvent.action, AuditEvent.details)
            .where(AuditEvent.conversation_id == 5012)
            .order_by(AuditEvent.id)
        ).all()
    assert [(e.actor, e.action) for e in events] == [
        ("Luis", "run_started"),
        ("agent", "run_finished"),
    ]
    assert events[1].details == {"status": "done", "verdict": "exception"}


def test_a_crash_in_the_background_leaves_a_failed_run_with_a_reason(
    client: TestClient, app_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def crash(*_: object) -> None:
        raise KeyError("bug")  # a bug in plain code, not an LLM failure

    monkeypatch.setattr(flow, "investigate", crash)
    client.post("/cases/5012/run")
    case = client.get("/cases/5012").json()
    assert (case["state"], case["run"]["state"]) == ("manual", "failed")
    assert case["run"]["error"] == "The check didn't finish. Try again, or reply yourself."
    with Session(app_db) as session:
        running = select(func.count()).where(AgentRun.status == "running")
        assert session.scalar(running) == 0


def test_a_stalled_run_shows_as_failed_so_luis_can_try_again(
    client: TestClient, app_db: Engine
) -> None:
    with Session(app_db) as session:
        run = AgentRun(conversation_id=5012, status="running", steps=[])
        run.started_at = datetime.now(UTC) - timedelta(minutes=10)
        session.add(run)
        session.commit()
    case = client.get("/cases/5012").json()
    assert (case["state"], case["run"]["state"]) == ("manual", "failed")
    assert case["run"]["error"] == "The check stopped before finishing. Try again."
    assert client.post("/cases/5012/run").json()["run"]["state"] in ("running", "done")


def test_a_background_task_that_cannot_start_still_ends_the_run(
    client: TestClient, app_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """E.g. the connection pool is exhausted before the flow even begins."""

    async def no_connection(*_: object) -> None:
        raise SQLAlchemyTimeout("QueuePool limit reached")

    monkeypatch.setattr(cases, "execute_run", no_connection)
    client.post("/cases/5012/run")
    case = client.get("/cases/5012").json()
    assert case["run"]["state"] == "failed"
    assert case["run"]["error"] == "The check didn't finish. Try again, or reply yourself."
