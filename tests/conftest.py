"""Shared fixtures.

Database tests run against a separate database (<name>_test) that is rebuilt
from the migrations at the start of every run, so they never touch real data.

Without a reachable Postgres they are skipped locally, but they fail in CI,
so nothing gets merged untested.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from db.config import get_settings
from db.session import make_engine
from sqlalchemy import URL, Engine, make_url, text
from sqlalchemy.exc import OperationalError

ROOT = Path(__file__).resolve().parents[1]


def _test_url(url: str) -> URL:
    parsed = make_url(url)
    return parsed.set(database=f"{parsed.database}_test")


def recreate(database_url: URL) -> None:
    admin = make_engine(database_url.set(database="postgres").render_as_string(False))
    try:
        with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{database_url.database}" WITH (FORCE)'))
            conn.execute(text(f'CREATE DATABASE "{database_url.database}"'))
    except OperationalError as error:
        if os.environ.get("CI"):
            raise
        pytest.skip(f"Postgres is not reachable, skipping database tests ({error.orig})")
    finally:
        admin.dispose()


def migrate(database_url: URL, revision: str = "head") -> None:
    config = Config(str(ROOT / "alembic.ini"))
    url = database_url.render_as_string(hide_password=False).replace("%", "%%")
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, revision)


def downgrade(database_url: URL, revision: str = "base") -> None:
    config = Config(str(ROOT / "alembic.ini"))
    url = database_url.render_as_string(hide_password=False).replace("%", "%%")
    config.set_main_option("sqlalchemy.url", url)
    command.downgrade(config, revision)


@pytest.fixture(scope="session")
def database_url() -> URL:
    """A fresh, migrated test database."""
    url = _test_url(get_settings().database_url)
    recreate(url)
    migrate(url)
    return url


@pytest.fixture(scope="session")
def app_db(database_url: URL) -> Iterator[Engine]:
    engine = make_engine(database_url.render_as_string(hide_password=False))
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def agent_db(database_url: URL) -> Iterator[Engine]:
    """Connected as the agent's read-only user."""
    url = _test_url(get_settings().agent_database_url)
    engine = make_engine(url.render_as_string(hide_password=False))
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def seeded(app_db: Engine) -> dict[str, int]:
    """Loads the sample data once per run. Returns the rows added per table."""
    from db.seed import seed

    return seed(app_db)


@pytest.fixture(autouse=True)
def no_jev(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never call the real Jev, even with a key in .env. A test can patch in its own."""

    async def unavailable(body: str, subject: str = "") -> None:
        return None

    monkeypatch.setattr("agents.flow.second_look", unavailable)
