"""Core and app schemas, and the agent's read-only user.

- core: the brief's five tables. The agent can only SELECT from them.
- app:  what this app owns (names, agent runs, decisions, refunds, audit).
  The agent has no access at all.

Revision ID: 0001
Revises:
"""

import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from db.config import get_settings
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS core")
    op.execute("CREATE SCHEMA IF NOT EXISTS app")

    op.create_table(
        "audit_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column(
            "at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("actor", sa.String(length=64), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("conversation_id", sa.Integer(), nullable=True),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_events")),
        schema="app",
    )
    op.create_index(
        op.f("ix_audit_events_conversation_id"),
        "audit_events",
        ["conversation_id"],
        unique=False,
        schema="app",
    )
    op.create_table(
        "member_profiles",
        sa.Column("member_id", sa.Integer(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("member_id", name=op.f("pk_member_profiles")),
        schema="app",
    )
    op.create_table(
        "accounts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("member_id", sa.Integer(), nullable=False),
        sa.Column("credit_union_id", sa.Integer(), nullable=False),
        sa.Column("account_number", sa.String(length=32), nullable=False),
        sa.Column("is_primary", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_accounts")),
        schema="core",
    )
    op.create_index(
        op.f("ix_accounts_member_id"), "accounts", ["member_id"], unique=False, schema="core"
    )
    op.create_table(
        "conversations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("member_id", sa.Integer(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "status IN ('waiting_for_bank', 'waiting_for_member', 'read_by_bank', 'closed')",
            name=op.f("ck_conversations_status"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conversations")),
        schema="core",
    )
    op.create_index(
        op.f("ix_conversations_member_id"),
        "conversations",
        ["member_id"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "agent_runs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("conversation_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("verdict", sa.String(length=16), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("steps", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('running', 'done', 'failed')", name=op.f("ck_agent_runs_status")
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["core.conversations.id"],
            name=op.f("fk_agent_runs_conversation_id_conversations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_runs")),
        schema="app",
    )
    op.create_index(
        op.f("ix_agent_runs_conversation_id"),
        "agent_runs",
        ["conversation_id"],
        unique=False,
        schema="app",
    )
    op.create_table(
        "messages",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("conversation_id", sa.Integer(), nullable=False),
        sa.Column("author_id", sa.String(length=32), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["core.conversations.id"],
            name=op.f("fk_messages_conversation_id_conversations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_messages")),
        schema="core",
    )
    op.create_index(
        op.f("ix_messages_conversation_id"),
        "messages",
        ["conversation_id"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "sub_accounts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(length=16), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("balance", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("available", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.CheckConstraint(
            "type IN ('SAVINGS', 'CHECKING', 'LOAN')", name=op.f("ck_sub_accounts_type")
        ),
        sa.ForeignKeyConstraint(
            ["account_id"], ["core.accounts.id"], name=op.f("fk_sub_accounts_account_id_accounts")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sub_accounts")),
        schema="core",
    )
    op.create_index(
        op.f("ix_sub_accounts_account_id"),
        "sub_accounts",
        ["account_id"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "decisions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("conversation_id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column("action", sa.String(length=8), nullable=False),
        sa.Column("reply", sa.Text(), nullable=False),
        sa.Column("decided_by", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "action IN ('approve', 'edit', 'reject')", name=op.f("ck_decisions_action")
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["core.conversations.id"],
            name=op.f("fk_decisions_conversation_id_conversations"),
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["app.agent_runs.id"], name=op.f("fk_decisions_run_id_agent_runs")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_decisions")),
        sa.UniqueConstraint("conversation_id", name=op.f("uq_decisions_conversation_id")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_decisions_idempotency_key")),
        schema="app",
    )
    op.create_table(
        "transactions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("sub_account_id", sa.Integer(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("balance_after", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("posting_ref", sa.String(length=13), nullable=False),
        sa.CheckConstraint(
            "posting_ref ~ '^\\d{8}-\\d{4}$'", name=op.f("ck_transactions_posting_ref_format")
        ),
        sa.ForeignKeyConstraint(
            ["sub_account_id"],
            ["core.sub_accounts.id"],
            name=op.f("fk_transactions_sub_account_id_sub_accounts"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transactions")),
        schema="core",
    )
    op.create_index(
        "ix_transactions_sub_account_date",
        "transactions",
        ["sub_account_id", "date"],
        unique=False,
        schema="core",
    )
    op.create_table(
        "refund_requests",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("decision_id", sa.UUID(), nullable=False),
        sa.Column("sub_account_id", sa.Integer(), nullable=False),
        sa.Column("fee_transaction_id", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'posted', 'failed')", name=op.f("ck_refund_requests_status")
        ),
        sa.CheckConstraint("amount > 0", name=op.f("ck_refund_requests_positive_amount")),
        sa.ForeignKeyConstraint(
            ["decision_id"],
            ["app.decisions.id"],
            name=op.f("fk_refund_requests_decision_id_decisions"),
        ),
        sa.ForeignKeyConstraint(
            ["fee_transaction_id"],
            ["core.transactions.id"],
            name=op.f("fk_refund_requests_fee_transaction_id_transactions"),
        ),
        sa.ForeignKeyConstraint(
            ["sub_account_id"],
            ["core.sub_accounts.id"],
            name=op.f("fk_refund_requests_sub_account_id_sub_accounts"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_refund_requests")),
        sa.UniqueConstraint("decision_id", name=op.f("uq_refund_requests_decision_id")),
        sa.UniqueConstraint(
            "fee_transaction_id", name=op.f("uq_refund_requests_fee_transaction_id")
        ),
        schema="app",
    )
    create_agent_reader()


def downgrade() -> None:
    drop_agent_reader_grants()
    op.drop_table("refund_requests", schema="app")
    op.drop_index("ix_transactions_sub_account_date", table_name="transactions", schema="core")
    op.drop_table("transactions", schema="core")
    op.drop_table("decisions", schema="app")
    op.drop_index(op.f("ix_sub_accounts_account_id"), table_name="sub_accounts", schema="core")
    op.drop_table("sub_accounts", schema="core")
    op.drop_index(op.f("ix_messages_conversation_id"), table_name="messages", schema="core")
    op.drop_table("messages", schema="core")
    op.drop_index(op.f("ix_agent_runs_conversation_id"), table_name="agent_runs", schema="app")
    op.drop_table("agent_runs", schema="app")
    op.drop_index(op.f("ix_conversations_member_id"), table_name="conversations", schema="core")
    op.drop_table("conversations", schema="core")
    op.drop_index(op.f("ix_accounts_member_id"), table_name="accounts", schema="core")
    op.drop_table("accounts", schema="core")
    op.drop_table("member_profiles", schema="app")
    op.drop_index(op.f("ix_audit_events_conversation_id"), table_name="audit_events", schema="app")
    op.drop_table("audit_events", schema="app")
    op.execute("DROP SCHEMA IF EXISTS app")
    op.execute("DROP SCHEMA IF EXISTS core")


def _agent_user() -> str:
    user = get_settings().agent_db_user
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", user):
        raise ValueError("AGENT_DB_USER must be a plain lowercase name")
    return user


def create_agent_reader() -> None:
    """The agent's user: SELECT on core only, and read-only even if a grant slips.

    Roles belong to the whole Postgres server, so this creates it once and only
    updates the password when it already exists (as in the test database).
    """
    user = _agent_user()
    password = get_settings().agent_db_password.get_secret_value().replace("'", "''")
    op.execute(f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{user}') THEN
                CREATE ROLE {user} LOGIN PASSWORD '{password}';
            ELSE
                ALTER ROLE {user} LOGIN PASSWORD '{password}';
            END IF;
        END $$
    """)
    op.execute(f"ALTER ROLE {user} SET default_transaction_read_only = on")
    op.execute(f'GRANT CONNECT ON DATABASE "{op.get_bind().engine.url.database}" TO {user}')
    op.execute(f"GRANT USAGE ON SCHEMA core TO {user}")
    op.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA core TO {user}")
    op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA core GRANT SELECT ON TABLES TO {user}")


def drop_agent_reader_grants() -> None:
    """Remove this database's grants. The role stays: other databases may use it."""
    user = _agent_user()
    op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA core REVOKE SELECT ON TABLES FROM {user}")
    op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA core FROM {user}")
    op.execute(f"REVOKE ALL ON SCHEMA core FROM {user}")
