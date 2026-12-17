"""End to end through the API, as the screen does it, with fake agents instead of Claude."""

from collections.abc import Iterator
from decimal import Decimal

import pytest
from db.models import RefundRequest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from tests.api_client import api_client, clean_app_tables
from tests.fakes import FakeAgent
from tests.test_flow import DRAFT, REFUND_EN


@pytest.fixture
def client(app_db: Engine, agent_db: Engine, seeded: dict[str, int]) -> Iterator[TestClient]:
    clean_app_tables(app_db)
    yield from api_client(app_db, agent_db, FakeAgent(REFUND_EN), FakeAgent(DRAFT))


def test_luis_runs_ana_reads_the_result_and_approves_twice_with_one_refund(
    client: TestClient, app_db: Engine
) -> None:
    queue = client.get("/cases").json()
    assert next(c for c in queue if c["id"] == 5012)["state"] == "new"

    assert client.post("/cases/5012/run").status_code == 202
    case = client.get("/cases/5012").json()
    for _ in range(50):  # the screen polls while the run is going
        if case["run"]["state"] != "running":
            break
        case = client.get("/cases/5012").json()

    assert (case["state"], case["verdict"], case["headline"]) == (
        "ready",
        "exception",
        "Refund $35?",
    )
    assert case["policy"]["quote"] == DRAFT.policy_quote  # the rule the writer quoted
    assert [p["description"] for p in case["day"]] == [
        "Card payment to City Power & Light",
        "Courtesy Pay fee",
        "Paycheck from Acme Logistics",
    ]

    decision = {
        "action": "approve",
        "reply": case["drafts"]["approve"],
        "idempotencyKey": "5d0c7d3e-ana-approve",
    }
    headers = {"Idempotency-Key": decision["idempotencyKey"]}
    first = client.post("/cases/5012/decision", json=decision, headers=headers)
    second = client.post("/cases/5012/decision", json=decision, headers=headers)  # double click

    assert (first.status_code, second.status_code) == (200, 200)
    assert first.json() == second.json()
    assert first.json()["state"] == "done"
    with Session(app_db) as session:
        refunds = session.scalars(select(RefundRequest)).all()
        assert [(r.amount, r.status) for r in refunds] == [(Decimal("35.00"), "pending")]

    queue = client.get("/cases").json()
    assert next(c for c in queue if c["id"] == 5012)["state"] == "done"
