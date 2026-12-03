"""Agent event log for SSE replay with Last-Event-ID.

Revision ID: 0006_agent_events
Revises: 0005_agent_runtime

与 0005 同样的幂等规则：Postgres 全新库若已由 0004 的 create_all 建表则整体跳过。
"""

from typing import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0006_agent_events"
down_revision: str | None = "0005_agent_runtime"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if "agentevent" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "agentevent",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_id", sa.Integer(), sa.ForeignKey("agentrun.id"), nullable=False),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("data", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_agentevent_run_id", "agentevent", ["run_id"])
    op.create_index("ix_agentevent_run_id_id", "agentevent", ["run_id", "id"])


def downgrade() -> None:
    op.drop_table("agentevent")
