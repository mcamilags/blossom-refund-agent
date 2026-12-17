"""One active run per conversation, guaranteed by the database, and runs a restart cut short."""

from collections.abc import Iterator

import pytest
from agents.flow import RESTARTED, fail_stale_runs, start_run
from db.models import AgentRun
from sqlalchemy import Engine, delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

CASE = 5010  # no other test runs the agent on it


@pytest.fixture
def app(app_db: Engine, seeded: dict[str, int]) -> Iterator[Session]:
    with Session(app_db) as session:
        yield session
        session.rollback()
        session.execute(delete(AgentRun).where(AgentRun.conversation_id == CASE))
        session.commit()


def test_the_database_refuses_a_second_running_run(app: Session) -> None:
    app.add(AgentRun(conversation_id=CASE, status="running", steps=[]))
    app.commit()
    app.add(AgentRun(conversation_id=CASE, status="running", steps=[]))
    with pytest.raises(IntegrityError, match="uq_agent_runs_one_running"):
        app.commit()


def test_finished_runs_stay_as_history(app: Session) -> None:
    app.add_all(AgentRun(conversation_id=CASE, status=s, steps=[]) for s in ("done", "failed"))
    app.add(AgentRun(conversation_id=CASE, status="running", steps=[]))
    app.commit()  # no error: only one is running


def test_starting_twice_returns_the_run_already_going(app: Session) -> None:
    first, created = start_run(app, CASE)
    again, created_again = start_run(app, CASE)
    assert (created, created_again) == (True, False)
    assert again.id == first.id


def test_runs_cut_short_by_a_restart_fail_with_a_reason(app: Session) -> None:
    run, _ = start_run(app, CASE)
    assert fail_stale_runs(app) >= 1
    app.refresh(run)
    assert (run.status, run.error) == ("failed", RESTARTED)
    assert run.finished_at is not None
    assert start_run(app, CASE)[1] is True  # the conversation is free again
