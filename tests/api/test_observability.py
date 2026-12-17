"""Structured logs: a request id on every request and every line, and nothing private in them."""

import io
import json
import logging
import sys
from collections.abc import Iterator

import pytest
from api.observability import JsonFormatter, request_id
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from tests.api.api_client import api_client, clean_app_tables
from tests.fakes import DRAFT, REFUND_EN, FakeAgent


@pytest.fixture
def client(app_db: Engine, agent_db: Engine, seeded: dict[str, int]) -> Iterator[TestClient]:
    clean_app_tables(app_db)
    yield from api_client(app_db, agent_db, FakeAgent(REFUND_EN), FakeAgent(DRAFT))


def test_every_response_carries_a_request_id(client: TestClient) -> None:
    assert len(client.get("/health").headers["X-Request-ID"]) == 32


def test_a_well_formed_caller_id_is_kept_and_a_bad_one_replaced(client: TestClient) -> None:
    kept = client.get("/health", headers={"X-Request-ID": "lb-7f3a"})
    assert kept.headers["X-Request-ID"] == "lb-7f3a"
    forged = client.get("/health", headers={"X-Request-ID": "x\nfake log line"})
    assert forged.headers["X-Request-ID"] != "x\nfake log line"


def test_a_run_logs_each_step_with_the_id_of_the_click_that_started_it(client: TestClient) -> None:
    out = io.StringIO()
    handler = logging.StreamHandler(out)
    handler.setFormatter(JsonFormatter())
    logging.getLogger().addHandler(handler)
    try:
        client.post("/cases/5012/run", headers={"X-Request-ID": "click-1"})
    finally:
        logging.getLogger().removeHandler(handler)
    lines = [json.loads(line) for line in out.getvalue().splitlines()]
    steps = [line for line in lines if line["msg"] == "step"]
    labels = ["Reading the message", "Checking the account", "Writing the reply"]
    assert [s["step"] for s in steps] == labels
    assert {s["request_id"] for s in steps} == {"click-1"}
    assert all("latency_ms" in s and "input_tokens" in s for s in steps)


def test_a_line_keeps_only_known_fields_and_the_error_type_not_its_text() -> None:
    record = logging.LogRecord("x", logging.ERROR, __file__, 1, "boom", None, None)
    record.member_text = "My SSN is 123-45-6789"  # not an allowed field
    try:
        raise ValueError("SELECT ... WHERE account_number = '884210'")
    except ValueError:
        record.exc_info = sys.exc_info()
    token = request_id.set("r-1")
    try:
        line = json.loads(JsonFormatter().format(record))
    finally:
        request_id.reset(token)
    assert line["request_id"] == "r-1" and line["error"] == "ValueError"
    assert "884210" not in json.dumps(line) and "member_text" not in line
