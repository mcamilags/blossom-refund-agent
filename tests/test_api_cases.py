"""GET /cases and GET /cases/{id}: exactly the shapes in frontend/src/api/types.ts."""

import asyncio
from collections.abc import Iterator

import pytest
from agents.classifier import Classification
from agents.flow import run_case
from api.present import plain_description
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from tests.api_client import api_client, clean_app_tables
from tests.fakes import FakeAgent
from tests.test_flow import DRAFT, REFUND_EN

SUMMARY_KEYS = {"id", "memberName", "subject", "preview", "receivedAt", "state"}


@pytest.fixture
def client(app_db: Engine, agent_db: Engine, seeded: dict[str, int]) -> Iterator[TestClient]:
    clean_app_tables(app_db)
    yield from api_client(app_db, agent_db, FakeAgent(REFUND_EN), FakeAgent(DRAFT))


def run_ana(app_db: Engine, agent_db: Engine, kind: Classification = REFUND_EN) -> None:
    with Session(agent_db) as read, Session(app_db) as app:
        asyncio.run(run_case(read, app, 5012, FakeAgent(kind), FakeAgent(DRAFT)))


@pytest.mark.parametrize(
    ("raw", "plain"),
    [
        ("Withdrawal Debit Card CITY POWER & LIGHT", "Card payment to City Power & Light"),
        ("Fee Withdrawal ; Courtesy Pay fee", "Courtesy Pay fee"),
        ("Deposit ACH ACME LOGISTICS*PAYROLL", "Paycheck from Acme Logistics"),
        ("Deposit Fee Refund Courtesy Pay Fee", "Courtesy Pay fee refund"),
        ("Deposit Fee Refund Out of Network Fee", "Out of network fee refund"),
        ("Withdrawal ACH NORTHSIDE RENT", "Payment to Northside Rent"),
        ("Something the core added later", "Something the core added later"),
    ],
)
def test_core_descriptions_become_plain_words(raw: str, plain: str) -> None:
    assert plain_description(raw) == plain


def test_the_queue_lists_every_conversation_with_the_member_name(client: TestClient) -> None:
    response = client.get("/cases")
    assert response.status_code == 200
    cases = {case["id"]: case for case in response.json()}
    ana = cases[5012]
    assert set(ana) == SUMMARY_KEYS  # no verdict yet, so no optional keys
    assert ana["memberName"] == "Ana Torres"
    assert ana["preview"] == "My paycheck came the same day. Can you refund this?"
    assert (ana["state"], ana["receivedAt"]) == ("new", "2026-09-15T08:12:44")
    assert {5008, 5010, 5011, 5015} <= set(cases)
    received = [case["receivedAt"] for case in response.json()]
    assert received == sorted(received, reverse=True)  # newest first


def test_a_new_case_shows_the_steps_ahead(client: TestClient) -> None:
    case = client.get("/cases/5012").json()
    assert case["state"] == "new"
    assert case["message"] == {
        "body": "My paycheck came the same day. Can you refund this?",
        "language": "en",
    }
    assert case["run"] == {
        "state": "idle",
        "steps": [
            {"label": "Reading the message", "state": "waiting"},
            {"label": "Checking the account", "state": "waiting"},
            {"label": "Writing the reply", "state": "waiting"},
        ],
    }
    assert "verdict" not in case and "drafts" not in case


def test_a_checked_case_has_everything_luis_needs(
    client: TestClient, app_db: Engine, agent_db: Engine
) -> None:
    run_ana(app_db, agent_db)
    case = client.get("/cases/5012").json()

    assert (case["state"], case["verdict"], case["headline"]) == (
        "ready",
        "exception",
        "Refund $35?",
    )
    assert case["amount"] == 35
    assert case["needsSupervisor"] is False
    assert case["account"] == {"name": "Everyday Checking", "last4": "4210"}
    assert case["run"]["state"] == "done"
    assert [step["state"] for step in case["run"]["steps"]] == ["done", "done", "done"]
    assert [(p["order"], p["description"], p["amount"]) for p in case["day"]] == [
        (1, "Card payment to City Power & Light", -60),
        (2, "Courtesy Pay fee", -35),
        (3, "Paycheck from Acme Logistics", 1400),
    ]
    assert [p.get("isFee", False) for p in case["day"]] == [False, True, False]
    assert [(r["date"], r["amount"], r["counts"]) for r in case["pastRefunds"]] == [
        ("2026-03-03", 35, True),  # newest first
        ("2026-01-20", 5, True),
    ]
    assert case["policy"]["quote"] == DRAFT.policy_quote
    assert case["drafts"] == {"approve": DRAFT.approve, "reject": DRAFT.reject}
    assert {check["key"] for check in case["checks"]} >= {"fee", "order", "debt", "limit"}
    assert all(set(a) == {"name", "last4", "balance"} for a in case["accounts"])

    summary = next(c for c in client.get("/cases").json() if c["id"] == 5012)
    assert (summary["state"], summary["verdict"]) == ("ready", "exception")


def test_an_injection_is_manual_with_its_reason(
    client: TestClient, app_db: Engine, agent_db: Engine
) -> None:
    dana = Classification(request="other", language="en", injection=True, confident=True)
    with Session(agent_db) as read, Session(app_db) as app:
        asyncio.run(run_case(read, app, 5015, FakeAgent(dana), FakeAgent(DRAFT)))
    case = client.get("/cases/5015").json()
    assert (case["state"], case["verdict"], case["headline"]) == ("manual", "manual", "Not handled")
    assert "override" in case["reason"]


def test_no_internal_ids_reach_the_screen(
    client: TestClient, app_db: Engine, agent_db: Engine
) -> None:
    run_ana(app_db, agent_db)
    text = client.get("/cases/5012").text
    assert "884210" not in text  # the full account number
    assert "posting_ref" not in text and "20260914-0005" not in text
    assert "sub_account" not in text and "member_id" not in text


def test_an_unknown_case_is_a_friendly_404(client: TestClient) -> None:
    response = client.get("/cases/999999")
    assert response.status_code == 404
    assert response.json() == {"error": "This case doesn't exist."}


def test_a_bad_case_id_is_a_friendly_422(client: TestClient) -> None:
    response = client.get("/cases/abc")
    assert response.status_code == 422
    assert response.json()["error"].startswith("Check id")


def test_closed_conversations_stay_out_of_the_queue(client: TestClient) -> None:
    """5009 is closed in the core and has no message from the member: nothing for Luis to do."""
    ids = {case["id"] for case in client.get("/cases").json()}
    assert 5009 not in ids
    assert 5012 in ids
    assert client.get("/cases/5009").status_code == 200  # still there if opened directly
