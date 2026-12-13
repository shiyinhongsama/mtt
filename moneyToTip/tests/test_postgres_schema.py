import os

import pytest
from sqlalchemy import inspect

from mtt.db import engine, init_db


def test_postgres_fresh_schema_and_extensions():
    if engine.dialect.name != "postgresql":
        pytest.skip("仅在 MTT_TEST_POSTGRES_URL 下验收")
    init_db()
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert {"user", "questionbank", "question", "questionstate", "reviewlog",
            "agentsession", "agentmessage", "agentrun", "agentstep", "agentapproval",
            "agentartifact"} <= tables
    with engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == "0008_agent_documents"
        extensions = set(connection.exec_driver_sql(
            "SELECT extname FROM pg_extension WHERE extname IN ('vector','pg_trgm')"
        ).scalars())
        assert extensions == {"vector", "pg_trgm"}
        assert connection.exec_driver_sql("SHOW TimeZone").scalar_one() == "UTC"
