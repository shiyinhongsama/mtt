"""Initialize a fresh PostgreSQL schema and required extensions.

Revision ID: 0004_postgres_baseline
Revises: 0003_user_preferences

SQLite 旧库升级到本版本时不做任何事。PostgreSQL 全新库由 init_db 先标记
0003 为旧版基线，再执行本版本建表；这是 fresh install，不是 SQLite 数据迁移。
"""

from typing import Sequence

from alembic import op
import sqlalchemy as sa
from sqlmodel import SQLModel

revision: str = "0004_postgres_baseline"
down_revision: str | None = "0003_user_preferences"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    if "user" not in sa.inspect(bind).get_table_names():
        import mtt.identity.models  # noqa: F401
        import mtt.corpus.models  # noqa: F401
        import mtt.capture.models  # noqa: F401
        import mtt.schedule.models  # noqa: F401
        import mtt.generate.models  # noqa: F401

        SQLModel.metadata.create_all(bind)


def downgrade() -> None:
    raise NotImplementedError("Fresh PostgreSQL baseline is not dropped automatically")
