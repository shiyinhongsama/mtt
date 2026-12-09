"""Add multi-bank/category/tag scopes to study plans.

Revision ID: 0007_plan_scopes
Revises: 0006_agent_events
"""

from typing import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0007_plan_scopes"
down_revision: str | None = "0006_agent_events"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("plan"):
        return
    existing = {column["name"] for column in inspector.get_columns("plan")}
    with op.batch_alter_table("plan") as batch:
        if "scope_type" not in existing:
            batch.add_column(sa.Column("scope_type", sa.String(), nullable=False,
                                       server_default="all", index=True))
        if "bank_ids" not in existing:
            batch.add_column(sa.Column("bank_ids", sa.String(), nullable=False, server_default="[]"))
        if "category_ids" not in existing:
            batch.add_column(sa.Column("category_ids", sa.String(), nullable=False, server_default="[]"))
        if "tags" not in existing:
            batch.add_column(sa.Column("tags", sa.String(), nullable=False, server_default="[]"))
    op.execute("""
        UPDATE plan
        SET scope_type = CASE WHEN bank_id IS NULL THEN 'all' ELSE 'bank' END,
            bank_ids = CASE WHEN bank_id IS NULL THEN '[]' ELSE '[' || bank_id || ']' END
    """)


def downgrade() -> None:
    with op.batch_alter_table("plan") as batch:
        batch.drop_column("tags")
        batch.drop_column("category_ids")
        batch.drop_column("bank_ids")
        batch.drop_column("scope_type")
