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

    # LLM on Amazon Bedrock. AWS credentials come from the standard AWS variables or profile.
    # Cross-region inference profiles: a bare model ID returns a 400 in most regions.
    aws_region: str = "us-east-1"
    bedrock_classifier_model_id: str = "us.anthropic.claude-haiku-5-5"
    bedrock_writer_model_id: str = "us.anthropic.claude-sonnet-5-5"
    # Each LLM step gives up after this many seconds, retries included, and goes to manual review.
    llm_timeout_s: float = 60
    # Attempts per Bedrock call; botocore waits longer between each one (exponential backoff).
    llm_max_attempts: int = 3


@lru_cache
def get_settings() -> Settings:
    return Settings()
