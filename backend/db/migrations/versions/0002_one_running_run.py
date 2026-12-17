"""At most one running agent run per conversation.

A partial unique index: finished runs (done, failed) stay as history, but two requests that
try to start a run at the same moment can't both succeed. The second gets an IntegrityError
and the API returns the run already going.

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "uq_agent_runs_one_running",
        "agent_runs",
        ["conversation_id"],
        unique=True,
        schema="app",
        postgresql_where=sa.text("status = 'running'"),
    )


def downgrade() -> None:
    op.drop_index("uq_agent_runs_one_running", table_name="agent_runs", schema="app")
