"""The MCP server: the agent's read tools, and nothing that can write."""

import asyncio
import json
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker
from tools import mcp_server

TOOLS = {"latest_member_message", "member_sub_accounts", "fees_between",
         "fee_refunds_between", "day_activity"}  # fmt: skip


@pytest.fixture(autouse=True)
def test_database(
    agent_db: Engine, seeded: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    monkeypatch.setattr(mcp_server, "agent_session", sessionmaker(agent_db))
    yield


def test_it_offers_the_five_read_tools_all_marked_read_only() -> None:
    tools = asyncio.run(mcp_server.server.list_tools())
    assert {t.name for t in tools} == TOOLS
    assert all(t.annotations and t.annotations.read_only_hint for t in tools)


def test_a_client_finds_anas_fee_the_way_the_agent_does() -> None:
    args = {"member_id": 301, "start": "2026-09-08", "end": "2026-09-15"}
    result = asyncio.run(mcp_server.server.call_tool("fees_between", args))
    found = json.dumps(getattr(result, "structured_content", None) or result, default=str)
    assert "Courtesy Pay" in found and "35" in found


def test_its_database_user_cannot_write(agent_db: Engine) -> None:
    # Two locks: the session is read-only, and the role has no UPDATE grant behind it.
    with Session(agent_db) as session, pytest.raises(DBAPIError):
        session.execute(text("UPDATE core.sub_accounts SET available = 0"))
