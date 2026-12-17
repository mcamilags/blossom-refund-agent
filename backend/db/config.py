"""Settings read from environment variables (or a local .env). No secrets in code."""

from functools import lru_cache
from typing import Literal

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

    # Requests per minute per client IP. The screen polls every 400 ms while the agent runs.
    api_requests_per_minute: int = 300

    # Which API serves the LLM steps: the Anthropic API (demo) or Amazon Bedrock (production).
    llm_provider: Literal["anthropic", "bedrock"] = "anthropic"

    # Anthropic API. Empty key: the SDK falls back to ANTHROPIC_API_KEY or `ant auth login`.
    anthropic_api_key: SecretStr = SecretStr("")
    anthropic_classifier_model_id: str = "claude-haiku-5-5"
    anthropic_writer_model_id: str = "claude-sonnet-5-5"

    # Amazon Bedrock. AWS credentials come from the standard AWS variables or profile.
    # Cross-region inference profiles: a bare model ID returns a 400 in most regions.
    aws_region: str = "us-east-1"
    bedrock_classifier_model_id: str = "us.anthropic.claude-haiku-5-5"
    bedrock_writer_model_id: str = "us.anthropic.claude-sonnet-5-5"

    # Each LLM step gives up after this many seconds, retries included, and goes to manual review.
    llm_timeout_s: float = 60
    # Attempts per LLM call, the first one included; waits grow between them (exponential backoff).
    llm_max_attempts: int = 3

    # Jev (TypeSafe), a fast second look at the message. Empty key: the flow runs without it.
    typesafe_api_key: SecretStr = SecretStr("")
    # shortcut: the moving alias, pin a build (e.g. jev-1.13.0) once the evals have run on it.
    jev_model_id: str = "jev-latest"
    # Jev answers in 70-500 ms; past this the classifier decides alone.
    jev_timeout_s: float = 3

    @property
    def classifier_model_id(self) -> str:
        if self.llm_provider == "bedrock":
            return self.bedrock_classifier_model_id
        return self.anthropic_classifier_model_id

    @property
    def writer_model_id(self) -> str:
        if self.llm_provider == "bedrock":
            return self.bedrock_writer_model_id
        return self.anthropic_writer_model_id


@lru_cache
def get_settings() -> Settings:
    return Settings()
