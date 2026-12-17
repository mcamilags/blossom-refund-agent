"""The agent's read-only tools as an MCP server, for any MCP client (Claude Code, Claude Desktop).

The same functions the flow calls, through the same database user: agent_reader can only
SELECT, so no client can change data through this server, whatever it asks. Run it with
`uv run python -m tools.mcp_server` (stdio).

shortcut: stdio for one trusted staff machine, no auth; serve streamable HTTP behind SSO before
sharing it, since the tools return member data.
"""

from collections.abc import Callable
from dataclasses import asdict
from datetime import date
from typing import Any

from db.session import agent_session
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from sqlalchemy.orm import Session

from tools import bank_data

server = MCPServer(
    name="blossom-core-readonly",
    instructions="Read-only access to a credit union member's messages, accounts and postings.",
)
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True)


def _read(query: Callable[[Session], Any]) -> Any:
    with agent_session() as session:
        found = query(session)
    if found is None:
        return None
    return [asdict(x) for x in found] if isinstance(found, list) else asdict(found)


@server.tool(annotations=READ_ONLY)
def latest_member_message(conversation_id: int) -> dict[str, Any] | None:
    """The member's latest message in a conversation, with its subject and date."""
    return _read(lambda s: bank_data.latest_member_message(s, conversation_id))  # type: ignore[no-any-return]


@server.tool(annotations=READ_ONLY)
def member_sub_accounts(member_id: int) -> list[dict[str, Any]]:
    """The member's savings, checking and loan sub-accounts, with balances."""
    return _read(lambda s: bank_data.member_sub_accounts(s, member_id))  # type: ignore[no-any-return]


@server.tool(annotations=READ_ONLY)
def fees_between(member_id: int, start: date, end: date) -> list[dict[str, Any]]:
    """Fees charged to the member between two dates, inclusive, in posting order."""
    return _read(lambda s: bank_data.fees_between(s, member_id, start, end))  # type: ignore[no-any-return]


@server.tool(annotations=READ_ONLY)
def fee_refunds_between(member_id: int, start: date, end: date) -> list[dict[str, Any]]:
    """Fee refunds the member got between two dates, inclusive, on any sub-account."""
    return _read(lambda s: bank_data.fee_refunds_between(s, member_id, start, end))  # type: ignore[no-any-return]


@server.tool(annotations=READ_ONLY)
def day_activity(sub_account_id: int, day: date) -> list[dict[str, Any]]:
    """Everything that posted on a sub-account that day, in processing order (posting_ref)."""
    return _read(lambda s: bank_data.day_activity(s, sub_account_id, day))  # type: ignore[no-any-return]


if __name__ == "__main__":
    server.run("stdio")
