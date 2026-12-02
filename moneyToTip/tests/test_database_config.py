import os

import pytest

from mtt.config import Settings
from mtt.db import build_engine


def test_default_database_engine_remains_sqlite():
    engine = build_engine(Settings(_env_file=None, database_url="sqlite:///mtt.db"))
    assert engine.dialect.name == "sqlite"
    engine.dispose()


def test_postgres_engine_uses_utc_and_statement_timeout():
    url = os.environ.get("MTT_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("MTT_TEST_POSTGRES_URL 未设置")
    engine = build_engine(Settings(_env_file=None, database_url=url))
    try:
        with engine.connect() as connection:
            assert connection.exec_driver_sql("SELECT 1").scalar_one() == 1
            assert connection.exec_driver_sql("SHOW TimeZone").scalar_one() == "UTC"
            assert connection.exec_driver_sql("SHOW statement_timeout").scalar_one() == "30s"
    finally:
        engine.dispose()


def test_postgres_pool_settings_come_from_environment(monkeypatch):
    monkeypatch.setenv("MTT_DB_POOL_SIZE", "7")
    monkeypatch.setenv("MTT_DB_MAX_OVERFLOW", "4")
    monkeypatch.setenv("MTT_DB_STATEMENT_TIMEOUT_MS", "12345")
    settings = Settings(_env_file=None)
    assert settings.db_pool_size == 7
    assert settings.db_max_overflow == 4
    assert settings.db_statement_timeout_ms == 12345
