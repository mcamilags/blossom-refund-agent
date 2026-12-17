"""Database connections.

There are two engines on purpose:
- app_engine: the app's own user, for migrations, the seed and Luis's decisions.
- agent_engine: the read-only user. Agents and tools only ever get this one, so
  even a buggy or misled agent cannot change data.
"""

from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from db.config import get_settings

CONNECT_TIMEOUT_S = 5
# Room for a burst of requests plus background runs. A request that still finds no free
# connection gives up after POOL_TIMEOUT_S with a 503, instead of hanging for 30 s.
POOL_SIZE, MAX_OVERFLOW, POOL_TIMEOUT_S = 10, 20, 5


def make_engine(url: str) -> Engine:
    timeout_ms = get_settings().db_statement_timeout_ms
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=POOL_SIZE,
        max_overflow=MAX_OVERFLOW,
        pool_timeout=POOL_TIMEOUT_S,
        connect_args={
            "connect_timeout": CONNECT_TIMEOUT_S,
            "options": f"-c statement_timeout={timeout_ms}",
        },
    )


@lru_cache
def app_engine() -> Engine:
    return make_engine(get_settings().database_url)


@lru_cache
def agent_engine() -> Engine:
    return make_engine(get_settings().agent_database_url)


def agent_session() -> Session:
    """A read-only session for agents and tools."""
    return sessionmaker(agent_engine())()
