"""agent_runtime.service：会话、消息与 Run 的领域服务。

重点验证 (session_id, client_message_id) 幂等（含唯一约束冲突路径）和 owner 隔离。
"""

import json
from pathlib import Path

import pytest
from sqlmodel import Session, create_engine, func, select

import mtt.db
from mtt.agent_runtime import service
from mtt.agent_runtime.models import AgentMessage, AgentRun, AgentSession
from mtt.agent_runtime.service import AgentRuntimeError
from mtt.corpus.maintenance import create_bank
from mtt.identity.service import create_user


@pytest.fixture
def db(tmp_path: Path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'runtime.db'}")
    monkeypatch.setattr(mtt.db, "engine", engine)
    mtt.db.run_migrations()
    with Session(engine) as session:
        alice, _ = create_user(session, "alice", password="local-test-password")
        bob, _ = create_user(session, "bob", password="local-test-password")
        ids = (alice.id, bob.id)
    return engine, *ids


def counts(engine) -> tuple[int, int, int]:
    with Session(engine) as session:
        return tuple(session.exec(select(func.count()).select_from(model)).one()
                     for model in (AgentSession, AgentRun, AgentMessage))  # type: ignore[return-value]


def text(value: str) -> list[dict]:
    return [{"type": "text", "text": value}]


def test_post_message_creates_queued_run_and_user_message(db):
    engine, alice, _ = db
    with Session(engine) as session:
        agent_session = service.create_session(session, alice, title="整理题库", mode="manage")
        message, run, created = service.post_message(
            session, alice, agent_session.id, client_message_id="c-1", parts=text("列出我的题库"))

        assert created is True
        assert message.role == "user" and message.run_id == run.id and message.status == "complete"
        assert json.loads(message.parts) == text("列出我的题库")
        assert run.session_id == agent_session.id and run.owner_id == alice
        assert run.status == "queued" and run.mode == "manage" and run.step_count == 0
        assert run.lease_owner == "" and run.lease_expires_at is None
    assert counts(engine) == (1, 1, 1)


def test_post_message_is_idempotent_per_session_and_client_id(db):
    engine, alice, _ = db
    with Session(engine) as session:
        first_session = service.create_session(session, alice)
        second_session = service.create_session(session, alice)

        first = service.post_message(session, alice, first_session.id, client_message_id="c-1",
                                     parts=text("第一次"))
        replay = service.post_message(session, alice, first_session.id, client_message_id="c-1",
                                      parts=text("网络重试，内容相同"))
        other = service.post_message(session, alice, first_session.id, client_message_id="c-2",
                                     parts=text("第二条"))
        elsewhere = service.post_message(session, alice, second_session.id, client_message_id="c-1",
                                         parts=text("另一个会话"))

        assert replay[2] is False and replay[0].id == first[0].id and replay[1].id == first[1].id
        assert json.loads(replay[0].parts) == text("第一次"), "重放必须返回原消息，而不是新内容"
        assert other[2] is True and other[0].id != first[0].id and other[1].id != first[1].id
        assert elsewhere[2] is True and elsewhere[0].id != first[0].id
        assert len(service.list_messages(session, alice, first_session.id)) == 2
    assert counts(engine) == (2, 3, 3)


def test_post_message_survives_unique_constraint_race(db):
    """并发重复请求：先插入的一方已提交，后一方撞唯一约束后必须回滚新 Run 并返回已有记录。"""
    engine, alice, _ = db
    with Session(engine) as session:
        agent_session = service.create_session(session, alice)
        # 模拟另一个请求抢先落库（绕过服务层的直接写入）
        session.add(AgentMessage(session_id=agent_session.id, run_id=None, role="user",
                                 client_message_id="c-race", parts="[]"))
        session.commit()

        message, run, created = service.post_message(
            session, alice, agent_session.id, client_message_id="c-race", parts=[])

        assert created is False and message.client_message_id == "c-race" and run is None
    assert counts(engine) == (1, 0, 1), "冲突后不得残留第二个 run 或 message"


def test_post_message_validates_input_and_session_ownership(db):
    engine, alice, bob = db
    with Session(engine) as session:
        agent_session = service.create_session(session, alice)
        bank_id = create_bank(session, alice, "Alice 的题库")["id"]

        with pytest.raises(AgentRuntimeError) as blank:
            service.post_message(session, alice, agent_session.id, client_message_id="   ", parts=[])
        assert blank.value.code == "invalid_input"

        with pytest.raises(AgentRuntimeError) as foreign:
            service.post_message(session, bob, agent_session.id, client_message_id="c-1", parts=[])
        assert foreign.value.code == "not_found"

        with pytest.raises(AgentRuntimeError) as bad_mode:
            service.create_session(session, alice, mode="teleport")
        assert bad_mode.value.code == "invalid_input"

        with pytest.raises(AgentRuntimeError) as foreign_bank:
            service.create_session(session, bob, bank_id=bank_id)
        assert foreign_bank.value.code == "bank_not_found"

        pinned = service.create_session(session, alice, bank_id=bank_id, mode="generate")
        assert pinned.bank_id == bank_id and pinned.mode == "generate"
    assert counts(engine) == (2, 0, 0), "失败的调用不得留下任何记录"


def test_runs_and_messages_are_owner_scoped(db):
    engine, alice, bob = db
    with Session(engine) as session:
        agent_session = service.create_session(session, alice, title="A")
        _, run, _ = service.post_message(session, alice, agent_session.id, client_message_id="c-1",
                                         parts=text("你好"))
        reply = service.append_message(session, run, role="assistant", parts=text("你好，有什么可以帮你？"))

        assert reply.run_id == run.id and reply.client_message_id is None and reply.status == "complete"
        assert [m.role for m in service.list_messages(session, alice, agent_session.id)] == ["user", "assistant"]

        with pytest.raises(AgentRuntimeError) as foreign_run:
            service.get_run(session, bob, run.id)
        assert foreign_run.value.code == "not_found"

        with pytest.raises(AgentRuntimeError) as foreign_messages:
            service.list_messages(session, bob, agent_session.id)
        assert foreign_messages.value.code == "not_found"

        with pytest.raises(AgentRuntimeError) as bad_role:
            service.append_message(session, run, role="wizard", parts=[])
        assert bad_role.value.code == "invalid_input"

        assert service.list_sessions(session, bob) == []
        assert [s.id for s in service.list_sessions(session, alice)] == [agent_session.id]
        assert service.get_run(session, alice, run.id).id == run.id
    assert counts(engine) == (1, 1, 2)


def test_archived_sessions_are_hidden_and_closed(db):
    engine, alice, _ = db
    with Session(engine) as session:
        keep = service.create_session(session, alice, title="keep")
        archive = service.create_session(session, alice, title="archive")
        service.archive_session(session, alice, archive.id)

        assert [s.id for s in service.list_sessions(session, alice)] == [keep.id]
        assert [s.id for s in service.list_sessions(session, alice, include_archived=True)] == [keep.id, archive.id]

        with pytest.raises(AgentRuntimeError) as foreign:
            service.archive_session(session, alice, keep.id + 1000)
        assert foreign.value.code == "not_found"

        with pytest.raises(AgentRuntimeError) as archived:
            service.post_message(session, alice, archive.id, client_message_id="c-late", parts=[])
        assert archived.value.code == "session_archived"
    assert counts(engine) == (2, 0, 0)
