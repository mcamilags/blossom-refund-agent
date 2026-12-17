"""The agent connects as a user that can only read the core banking tables."""

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError


def test_agent_can_read_core_tables(agent_db: Engine) -> None:
    with agent_db.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM core.transactions")).scalar_one() >= 0


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO core.accounts VALUES (1, 1, 1, '1', true)",
        "UPDATE core.sub_accounts SET balance = 1000000",
        "DELETE FROM core.transactions",
    ],
)
def test_agent_cannot_change_core_tables(agent_db: Engine, statement: str) -> None:
    with agent_db.connect() as conn, pytest.raises(DBAPIError):
        conn.execute(text(statement))


def test_agent_cannot_write_even_in_a_read_write_transaction(agent_db: Engine) -> None:
    with agent_db.connect() as conn, pytest.raises(DBAPIError, match="permission denied"):
        conn.execute(text("SET TRANSACTION READ WRITE"))
        conn.execute(text("INSERT INTO core.accounts VALUES (1, 1, 1, '1', true)"))


def test_agent_cannot_see_app_tables(agent_db: Engine) -> None:
    with agent_db.connect() as conn, pytest.raises(DBAPIError, match="permission denied"):
        conn.execute(text("SELECT * FROM app.decisions"))
