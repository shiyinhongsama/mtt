"""Agent Runtime tables: sessions, messages, runs, steps, approvals and artifacts.

Revision ID: 0005_agent_runtime
Revises: 0004_postgres_baseline

PostgreSQL 全新库由 0004 的 create_all 一并建好这些表（模型已注册进 metadata），本版本检测到
agentsession 已存在就整体跳过；SQLite 旧库升级则由本版本逐表创建。两条路径得到的结构一致，
由 tests/test_agent_runtime_schema.py 统一断言。
"""

from typing import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0005_agent_runtime"
down_revision: str | None = "0004_postgres_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column]:
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)]


def upgrade() -> None:
    if "agentsession" in sa.inspect(op.get_bind()).get_table_names():
        return

    op.create_table(
        "agentsession",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("mode", sa.String(), nullable=False),
        sa.Column("bank_id", sa.Integer(), sa.ForeignKey("questionbank.id"), nullable=True),
        sa.Column("summary", sa.String(), nullable=False),
        sa.Column("summary_upto_message_id", sa.Integer(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_agentsession_owner_id", "agentsession", ["owner_id"])

    op.create_table(
        "agentrun",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("agentsession.id"), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("intent", sa.String(), nullable=False),
        sa.Column("mode", sa.String(), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("max_steps", sa.Integer(), nullable=False),
        sa.Column("step_count", sa.Integer(), nullable=False),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("usage", sa.String(), nullable=False),
        sa.Column("result", sa.String(), nullable=False),
        sa.Column("error", sa.String(), nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("lease_owner", sa.String(), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_agentrun_owner_id", "agentrun", ["owner_id"])
    op.create_index("ix_agentrun_session_id", "agentrun", ["session_id"])
    op.create_index("ix_agentrun_status", "agentrun", ["status"])

    op.create_table(
        "agentartifact",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("storage_key", sa.String(), nullable=False),
        sa.Column("mime", sa.String(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(), nullable=False),
        sa.Column("meta", sa.String(), nullable=False),
        *_timestamps(),
    )
    op.create_index("ix_agentartifact_owner_id", "agentartifact", ["owner_id"])

    op.create_table(
        "agentmessage",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("agentsession.id"), nullable=False),
        sa.Column("run_id", sa.Integer(), sa.ForeignKey("agentrun.id"), nullable=True),
        sa.Column("role", sa.String(), nullable=False),
        sa.Column("parts", sa.String(), nullable=False),
        sa.Column("client_message_id", sa.String(), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
        *_timestamps(),
    )
    op.create_index("ix_agentmessage_session_id", "agentmessage", ["session_id"])
    op.create_index("ix_agentmessage_run_id", "agentmessage", ["run_id"])
    op.create_index("ix_agentmessage_client_message_id", "agentmessage", ["client_message_id"])
    op.create_index("uq_agentmessage_session_client", "agentmessage",
                    ["session_id", "client_message_id"], unique=True)

    op.create_table(
        "agentstep",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_id", sa.Integer(), sa.ForeignKey("agentrun.id"), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("tool", sa.String(), nullable=False),
        sa.Column("args_summary", sa.String(), nullable=False),
        sa.Column("artifact_id", sa.Integer(), sa.ForeignKey("agentartifact.id"), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("error", sa.String(), nullable=False),
        *_timestamps(),
    )
    op.create_index("ix_agentstep_run_id", "agentstep", ["run_id"])
    op.create_index("uq_agentstep_run_seq", "agentstep", ["run_id", "seq"], unique=True)

    op.create_table(
        "agentapproval",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_id", sa.Integer(), sa.ForeignKey("agentrun.id"), nullable=False),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("payload", sa.String(), nullable=False),
        sa.Column("payload_hash", sa.String(), nullable=False),
        sa.Column("risk", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", sa.Integer(), sa.ForeignKey("user.id"), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
    )
    op.create_index("ix_agentapproval_run_id", "agentapproval", ["run_id"])
    op.create_index("ix_agentapproval_owner_id", "agentapproval", ["owner_id"])
    op.create_index("ix_agentapproval_status", "agentapproval", ["status"])


def downgrade() -> None:
    for table in ("agentapproval", "agentstep", "agentmessage", "agentartifact", "agentrun", "agentsession"):
        op.drop_table(table)
