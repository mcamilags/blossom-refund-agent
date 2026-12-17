"""Luis's edits and rejections become eval cases."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from evals.feedback import expected_verdict, feedback_cases
from tests.api.api_client import api_client, clean_app_tables
from tests.fakes import DRAFT, REFUND_EN, FakeAgent


def test_a_refused_refund_expects_a_decline() -> None:
    assert expected_verdict("reject", "refund") == "decline"


def test_an_edit_keeps_the_verdict() -> None:
    assert expected_verdict("edit", "exception") == "exception"


def test_a_rejected_exception_agrees_with_it() -> None:
    assert expected_verdict("reject", "exception") == "exception"


def test_a_run_without_a_verdict_says_nothing() -> None:
    assert expected_verdict("reject", None) is None


@pytest.fixture
def client(app_db: Engine, agent_db: Engine, seeded: dict[str, int]) -> Iterator[TestClient]:
    clean_app_tables(app_db)
    yield from api_client(app_db, agent_db, FakeAgent(REFUND_EN), FakeAgent(DRAFT))


def decide(client: TestClient, case: int, action: str, key: str) -> None:
    body = {"action": action, "reply": "Hi, thanks for writing.", "idempotencyKey": key}
    response = client.post(f"/cases/{case}/decision", json=body, headers={"Idempotency-Key": key})
    assert response.status_code == 200, response.text


def test_what_luis_rejects_or_edits_joins_the_evals_and_approvals_dont(
    client: TestClient, app_db: Engine
) -> None:
    client.post("/cases/5012/run")  # Ana: an exception
    decide(client, 5012, "reject", "feedback-key-01")
    client.post("/cases/5014/run")
    decide(client, 5014, "approve", "feedback-key-02")

    with Session(app_db) as session:
        cases = feedback_cases(session)
    assert [(c.conversation_id, c.verdict) for c in cases] == [(5012, "exception")]
    assert "without a refund" in cases[0].name
