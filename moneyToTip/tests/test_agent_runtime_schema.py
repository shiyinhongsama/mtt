"""Agent Runtime 表结构：三条建表路径都要得到同一组表、索引与唯一约束。

- SQLite 全新安装：SQLModel.metadata.create_all
- SQLite 旧库升级：0001 → 0005 逐个 Alembic 版本
- Postgres 全新安装：0004 的 create_all 已建好 agent 表，0005 必须幂等跳过（这里用 SQLite 模拟）
"""

import sqlite3
from pathlib import Path

import mtt.db
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

AGENT_TABLES = {"agentsession", "agentmessage", "agentrun", "agentstep", "agentapproval", "agentartifact",
               "agentevent"}
HEAD = "0008_agent_documents"


def _config(db: Path) -> Config:
    root = Path(__file__).parents[1]
    cfg = Config(str(root / "mtt" / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "mtt" / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db}")
    return cfg


def _legacy_db(db: Path) -> None:
    with sqlite3.connect(db) as conn:
        conn.executescript("""
            CREATE TABLE questionstate (
              id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, question_id INTEGER NOT NULL,
              status TEXT NOT NULL, interval_days INTEGER NOT NULL, reps INTEGER NOT NULL,
              due_date TEXT NOT NULL);
            CREATE TABLE reviewlog (
              id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, question_id INTEGER NOT NULL,
              client_id TEXT NOT NULL, correct BOOLEAN NOT NULL, rating TEXT NOT NULL,
              duration_ms INTEGER NOT NULL, is_help_request BOOLEAN NOT NULL,
              reviewed_at DATETIME NOT NULL);
        """)


def _unique_indexes(engine, table: str) -> set[frozenset[str]]:
    return {frozenset(index["column_names"])
            for index in inspect(engine).get_indexes(table) if index["unique"]}


def _assert_agent_schema(engine) -> None:
    inspector = inspect(engine)
    assert AGENT_TABLES <= set(inspector.get_table_names())
    assert frozenset({"session_id", "client_message_id"}) in _unique_indexes(engine, "agentmessage")
    assert frozenset({"run_id", "seq"}) in _unique_indexes(engine, "agentstep")

    foreign_keys = {
        (table, fk["referred_table"])
        for table in AGENT_TABLES for fk in inspector.get_foreign_keys(table)
    }
    assert {("agentmessage", "agentsession"), ("agentmessage", "agentrun"),
            ("agentrun", "agentsession"), ("agentstep", "agentrun"),
            ("agentapproval", "agentrun"), ("agentsession", "user"),
            ("agentrun", "user"), ("agentartifact", "user")} <= foreign_keys

    indexed = {index["name"] for index in inspect(engine).get_indexes("agentrun")}
    assert {"ix_agentrun_session_id", "ix_agentrun_owner_id", "ix_agentrun_status"} <= indexed
    event_indexes = {frozenset(i["column_names"]) for i in inspect(engine).get_indexes("agentevent")}
    assert frozenset({"run_id", "id"}) in event_indexes, "事件按 (run_id, id) 建索引以支持 Last-Event-ID 回放"
    for table, column in (("agentsession", "owner_id"), ("agentmessage", "session_id"),
                          ("agentapproval", "run_id"), ("agentartifact", "owner_id")):
        assert column in {c for i in inspect(engine).get_indexes(table) for c in i["column_names"]}


def test_fresh_install_has_agent_runtime_schema(tmp_path: Path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    monkeypatch.setattr(mtt.db, "engine", engine)
    mtt.db.run_migrations()
    _assert_agent_schema(engine)


def test_legacy_upgrade_reaches_agent_runtime_head(tmp_path: Path):
    db = tmp_path / "legacy.db"
    _legacy_db(db)
    cfg = _config(db)
    command.stamp(cfg, "0001_baseline")
    command.upgrade(cfg, "head")
    engine = create_engine(f"sqlite:///{db}")
    _assert_agent_schema(engine)
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == (HEAD,)


def test_migration_skips_tables_already_created_by_baseline(tmp_path: Path):
    """Postgres fresh install：0004 的 create_all 已含 agent 表（模型已注册），0005 不得重复建表。"""
    db = tmp_path / "baseline.db"
    cfg = _config(db)
    command.stamp(cfg, "0003_user_preferences")
    import mtt.agent_runtime.models  # noqa: F401
    import mtt.capture.models  # noqa: F401
    import mtt.corpus.models  # noqa: F401
    import mtt.generate.models  # noqa: F401
    import mtt.identity.models  # noqa: F401
    import mtt.schedule.models  # noqa: F401
    from sqlmodel import SQLModel

    engine = create_engine(f"sqlite:///{db}")
    SQLModel.metadata.create_all(engine)
    command.stamp(cfg, "0004_postgres_baseline")

    command.upgrade(cfg, "head")

    _assert_agent_schema(engine)
    assert inspect(engine).get_table_names().count("agentsession") == 1
