"""Settings read from environment variables (or a local .env). No secrets in code."""

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # The app's own user: owns the schema, runs migrations, records decisions.
    database_url: str = "postgresql+psycopg://blossom:blossom@localhost:5432/blossom"
    # The agent's user: can only SELECT from the core tables.
    agent_database_url: str = "postgresql+psycopg://agent_reader:change-me@localhost:5432/blossom"
    agent_db_user: str = "agent_reader"
    agent_db_password: SecretStr = SecretStr("change-me")
    # Every query gives up after this long instead of hanging a request.
    db_statement_timeout_ms: int = 5000


@lru_cache
def get_settings() -> Settings:
    return Settings()
