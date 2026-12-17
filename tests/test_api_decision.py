"""POST /cases/{id}/decision: validated, idempotent, one transaction, one refund at most."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from typing import Any

import pytest
from agents.classifier import Classification
from agents.flow import start_run
from db.models import AuditEvent, Decision, RefundRequest, SubAccount
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from tests.api_client import api_client, clean_app_tables
from tests.fakes import FakeAgent
from tests.test_flow import DRAFT, REFUND_EN

REPLY = "Hi, we've refunded the $35 fee to your Everyday Checking."


@pytest.fixture
def client(app_db: Engine, agent_db: Engine, seeded: dict[str, int]) -> Iterator[TestClient]:
    clean_app_tables(app_db)
    yield from api_client(app_db, agent_db, FakeAgent(REFUND_EN), FakeAgent(DRAFT))


def decide(
    client: TestClient, case: int = 5012, key: str = "key-ana-0001", **body: Any
) -> Response:
    payload = {"action": "approve", "reply": REPLY, "idempotencyKey": key, **body}
    return client.post(f"/cases/{case}/decision", json=payload, headers={"Idempotency-Key": key})


def rows(app_db: Engine) -> tuple[list[Decision], list[RefundRequest], list[AuditEvent]]:
    with Session(app_db) as s:
        decisions = list(s.scalars(select(Decision)))
        refunds = list(s.scalars(select(RefundRequest)))
        audit = list(s.scalars(select(AuditEvent).where(AuditEvent.action == "decided")))
        return decisions, refunds, audit


def test_approving_saves_the_decision_the_refund_and_the_audit(
    client: TestClient, app_db: Engine
) -> None:
    client.post("/cases/5012/run")
    response = decide(client)

    assert response.status_code == 200
    case = response.json()
    assert case["state"] == "done"
    assert {k: case["decision"][k] for k in ("action", "by", "reply")} == {
        "action": "approve",
        "by": "Luis",
        "reply": REPLY,
    }
    decisions, refunds, audit = rows(app_db)
    assert len(decisions) == len(refunds) == len(audit) == 1
    refund = refunds[0]
    assert (refund.amount, refund.status, refund.decision_id) == (
        Decimal("35.00"),
        "pending",
        decisions[0].id,
    )
    with Session(app_db) as s:
        assert s.get_one(SubAccount, refund.sub_account_id).name == "Everyday Checking"
    assert audit[0].actor == "Luis"
    assert audit[0].details["refund_amount"] == "35.00"
    assert audit[0].details["verdict"] == "exception"  # why: what the agent found


def test_the_same_decision_twice_refunds_once(client: TestClient, app_db: Engine) -> None:
    client.post("/cases/5012/run")
    first, second = decide(client), decide(client)

    assert (first.status_code, second.status_code) == (200, 200)
    assert first.json()["decision"] == second.json()["decision"]
    decisions, refunds, audit = rows(app_db)
    assert (len(decisions), len(refunds), len(audit)) == (1, 1, 1)


def test_two_identical_requests_at_the_same_moment_refund_once(
    client: TestClient, app_db: Engine
) -> None:
    client.post("/cases/5012/run")
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: decide(client), range(2)))

    assert [r.status_code for r in responses] == [200, 200]
    decisions, refunds, _ = rows(app_db)
    assert (len(decisions), len(refunds)) == (1, 1)


def test_a_new_decision_on_a_decided_case_is_refused(client: TestClient, app_db: Engine) -> None:
    client.post("/cases/5012/run")
    decide(client)
    again = decide(client, key="key-ana-0002", action="reject", reply="Hi, sorry.")
    assert again.status_code == 409
    assert again.json() == {"error": "This case is already decided."}
    assert len(rows(app_db)[1]) == 1


def test_rejecting_sends_the_reply_without_a_refund(client: TestClient, app_db: Engine) -> None:
    client.post("/cases/5012/run")
    response = decide(client, action="reject", reply="Hi, we can't refund this fee.")
    assert response.status_code == 200
    assert response.json()["decision"]["action"] == "reject"
    decisions, refunds, audit = rows(app_db)
    assert (len(decisions), len(refunds)) == (1, 0)
    assert audit[0].details["refund_amount"] is None


def test_a_manual_case_can_get_a_reply_from_luis(client: TestClient, app_db: Engine) -> None:
    response = decide(
        client, case=5008, key="key-5008-001", action="reject", reply="Hi, I'll check."
    )
    assert response.status_code == 200
    assert rows(app_db)[1] == []


@pytest.mark.parametrize(
    ("setup", "case", "error"),
    [
        ("none", 5012, "There's no fee to refund in this case. Send a reply without a refund."),
        ("decline", 5016, "This fee doesn't qualify for a refund. Send a reply without a refund."),
        ("running", 5012, "The check is still running. Wait for it to finish."),
    ],
)
def test_a_refund_the_evidence_doesnt_support_is_refused(
    client: TestClient, app_db: Engine, setup: str, case: int, error: str
) -> None:
    if setup == "decline":
        client.post(f"/cases/{case}/run")
    if setup == "running":
        with Session(app_db) as s:
            start_run(s, case)
    response = decide(client, case=case, key=f"key-{setup}-01")
    assert (response.status_code, response.json()) == (409, {"error": error})
    assert rows(app_db) == ([], [], [])


def test_a_refund_over_the_limit_needs_a_supervisor(
    client: TestClient, app_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agents import rules

    monkeypatch.setattr(rules, "LUIS_APPROVAL_LIMIT", Decimal("20"))
    client.post("/cases/5012/run")
    response = decide(client)
    assert response.status_code == 409
    assert response.json() == {"error": "This refund is over your limit and needs a supervisor."}


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"action": "refund_500"}, "action"),
        ({"reply": "x" * 2001}, "reply"),
        ({"reply": "   "}, "reply"),
        ({"amount": 500}, "amount"),  # the client never sets the amount
    ],
)
def test_bad_input_is_refused_with_the_field_named(
    client: TestClient, app_db: Engine, change: dict[str, Any], field: str
) -> None:
    client.post("/cases/5012/run")
    response = decide(client, **change)
    assert response.status_code == 422
    assert response.json()["error"].startswith(f"Check {field}")
    assert rows(app_db)[0] == []


def test_the_idempotency_header_is_required_and_must_match(client: TestClient) -> None:
    body = {"action": "reject", "reply": "Hi.", "idempotencyKey": "key-header-01"}
    missing = client.post("/cases/5012/decision", json=body)
    assert missing.status_code == 422
    assert missing.json()["error"].startswith("Check Idempotency-Key")

    other = client.post(
        "/cases/5012/decision", json=body, headers={"Idempotency-Key": "key-header-02"}
    )
    assert other.status_code == 422
    assert other.json() == {"error": "The request's two idempotency keys don't match."}


def test_a_key_used_for_another_case_is_refused(client: TestClient) -> None:
    decide(client, case=5008, key="key-shared-01", action="reject", reply="Hi.")
    response = decide(client, case=5012, key="key-shared-01", action="reject", reply="Hi.")
    assert response.status_code == 409
    assert response.json() == {"error": "This request was already used for another case."}


def test_deciding_an_unknown_case_is_a_404(client: TestClient) -> None:
    response = decide(client, case=999999, key="key-unknown-1", action="reject", reply="Hi.")
    assert response.status_code == 404


def test_classifier_said_not_a_refund_so_approve_is_refused(client: TestClient) -> None:
    other = Classification(request="other", language="en", injection=False, confident=True)
    from api.deps import agents

    client.app.dependency_overrides[agents] = lambda: (FakeAgent(other), FakeAgent(DRAFT))  # type: ignore[attr-defined]
    client.post("/cases/5010/run")
    response = decide(client, case=5010, key="key-5010-001")
    assert response.status_code == 409
    assert response.json()["error"].startswith("There's no fee to refund")


@pytest.mark.parametrize("change", [{"reply": "Hi, a different reply."}, {"action": "reject"}])
def test_the_same_key_with_different_details_is_refused(
    client: TestClient, app_db: Engine, change: dict[str, Any]
) -> None:
    """A retry repeats the request exactly; the same key with new content is a client bug."""
    client.post("/cases/5012/run")
    assert decide(client).status_code == 200
    response = decide(client, **change)
    assert response.status_code == 409
    assert response.json() == {"error": "This request was already sent with different details."}
    decisions, refunds, _ = rows(app_db)
    assert (len(decisions), len(refunds), decisions[0].reply) == (1, 1, REPLY)


def test_the_case_shows_who_did_what_and_when(client: TestClient) -> None:
    """The audit trail, in plain words, oldest first. No internal names or ids."""
    assert client.get("/cases/5012").json().get("history") is None
    client.post("/cases/5012/run")
    case = decide(client).json()

    history = case["history"]
    assert [(h["who"], h["what"]) for h in history] == [
        ("Luis", "Started a check"),
        ("Assistant", "Finished the check: refund as an exception"),
        ("Luis", "Approved a $35.00 refund and sent the reply"),
    ]
    assert history[2]["why"] == case["reason"]
    assert all(h["at"] for h in history)


def test_rejecting_shows_in_the_history_without_a_refund(client: TestClient) -> None:
    client.post("/cases/5012/run")
    case = decide(client, action="reject").json()
    assert case["history"][-1]["what"] == "Sent the reply without a refund"
