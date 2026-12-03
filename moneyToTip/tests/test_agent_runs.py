"""agent_runtime.runs：Run 状态机、数据库队列领取、租约心跳、协作式取消与崩溃接管。

SQLite 下验证队列不变量；Postgres 的 FOR UPDATE SKIP LOCKED 分支需在 MTT_TEST_POSTGRES_URL 下补跑。
"""

import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from sqlmodel import Session, create_engine

import mtt.db
from mtt.agent_runtime import runs, service
from mtt.agent_runtime.models import AgentRun
from mtt.agent_runtime.service import AgentRuntimeError
from mtt.identity.service import create_user
from mtt.timeutil import utcnow


@pytest.fixture
def db(tmp_path: Path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'queue.db'}")
    monkeypatch.setattr(mtt.db, "engine", engine)
    mtt.db.run_migrations()
    with Session(engine) as session:
        alice, _ = create_user(session, "alice", password="local-test-password")
        alice_id = alice.id
    return engine, alice_id


def enqueue(session, owner_id, session_id, n=1) -> list[AgentRun]:
    created = [service.post_message(session, owner_id, session_id, client_message_id=uuid.uuid4().hex,
                                    parts=[{"type": "text", "text": f"m{i}"}])[1] for i in range(n)]
    return created


def load(engine, run_id) -> AgentRun:
    with Session(engine) as session:
        return session.get(AgentRun, run_id)


def test_transition_table_is_enforced_and_stamps_times(db):
    engine, alice = db
    with Session(engine) as session:
        session_id = service.create_session(session, alice).id
        run = enqueue(session, alice, session_id)[0]
        run_id = run.id

    with Session(engine) as session:
        assert runs.transition(session, session.get(AgentRun, run_id), "running").status == "running"
    running = load(engine, run_id)
    assert running.started_at is not None and running.finished_at is None

    with Session(engine) as session:
        for illegal in ("queued", "running"):
            with pytest.raises(AgentRuntimeError) as bad:
                runs.transition(session, session.get(AgentRun, run_id), illegal)
            assert bad.value.code == "invalid_transition"

    with Session(engine) as session:
        waiting = runs.transition(session, session.get(AgentRun, run_id), "waiting_approval")
        assert waiting.status == "waiting_approval" and waiting.lease_owner == ""
        requeued = runs.transition(session, waiting, "queued")
        assert requeued.status == "queued" and requeued.lease_owner == "" and requeued.lease_expires_at is None

    with Session(engine) as session:
        done = runs.transition(session, session.get(AgentRun, run_id), "running")
        runs.transition(session, done, "failed", error={"code": "model_http", "message": "503"})
    finished = load(engine, run_id)
    assert finished.status == "failed" and finished.finished_at is not None
    assert '"model_http"' in finished.error

    with Session(engine) as session:
        for terminal in ("running", "queued", "succeeded"):
            with pytest.raises(AgentRuntimeError) as closed:
                runs.transition(session, session.get(AgentRun, run_id), terminal)
            assert closed.value.code == "invalid_transition"


def test_claim_next_is_exclusive_and_sets_lease(db):
    engine, alice = db
    with Session(engine) as session:
        session_id = service.create_session(session, alice).id
        ids = [run.id for run in enqueue(session, alice, session_id, n=3)]

    claimed = []
    for worker in ("w1", "w2", "w1"):
        with Session(engine) as session:
            run = runs.claim_next(session, worker, lease_seconds=30)
        claimed.append((worker, run.id))
    with Session(engine) as session:
        assert runs.claim_next(session, "w1") is None

    assert [run_id for _, run_id in claimed] == ids, "按入队顺序领取"
    for worker, run_id in claimed:
        run = load(engine, run_id)
        assert run.status == "running" and run.lease_owner == worker
        assert run.started_at is not None and run.heartbeat_at is not None
        assert run.lease_expires_at > utcnow() + timedelta(seconds=25)


def test_heartbeat_extends_lease_only_for_the_owner(db):
    engine, alice = db
    with Session(engine) as session:
        session_id = service.create_session(session, alice).id
        enqueue(session, alice, session_id)
        run = runs.claim_next(session, "w1", lease_seconds=30)
        run_id = run.id

    with Session(engine) as session:
        assert runs.heartbeat(session, run_id, "w2", lease_seconds=30) is False
        assert runs.heartbeat(session, run_id, "w1", lease_seconds=120) is True
    run = load(engine, run_id)
    assert run.lease_expires_at > utcnow() + timedelta(seconds=100)

    with Session(engine) as session:
        assert runs.transition(session, session.get(AgentRun, run_id), "succeeded").status == "succeeded"
        assert runs.heartbeat(session, run_id, "w1") is False, "已结束的 run 不再有心跳"


def test_expired_lease_is_requeued_for_takeover(db):
    engine, alice = db
    with Session(engine) as session:
        session_id = service.create_session(session, alice).id
        stale, fresh, queued = enqueue(session, alice, session_id, n=3)
        runs.claim_next(session, "dead-worker", lease_seconds=30)
        assert runs.claim_next(session, "alive-worker", lease_seconds=300).id == fresh.id
        stale_id, fresh_id, queued_id = stale.id, fresh.id, queued.id
        first_started = load(engine, stale_id).started_at

    future = utcnow() + timedelta(seconds=31)
    with Session(engine) as session:
        assert runs.reclaim_expired_leases(session, now=future) == 1

    stale, fresh, queued = load(engine, stale_id), load(engine, fresh_id), load(engine, queued_id)
    assert stale.status == "queued" and stale.lease_owner == "" and stale.lease_expires_at is None
    assert stale.started_at == first_started, "保留首次开始时间，重试时能算总耗时"
    assert fresh.status == "running" and fresh.lease_owner == "alive-worker"
    assert queued.status == "queued"

    with Session(engine) as session:
        assert runs.reclaim_expired_leases(session, now=future) == 0


def test_cancel_is_immediate_when_queued_and_cooperative_when_running(db):
    engine, alice = db
    with Session(engine) as session:
        session_id = service.create_session(session, alice).id
        first, second = enqueue(session, alice, session_id, n=2)
        first_id, second_id = first.id, second.id

    with Session(engine) as session:
        cancelled = runs.request_cancel(session, alice, first_id)
        assert cancelled.status == "cancelled" and cancelled.finished_at is not None

    with Session(engine) as session:
        assert runs.claim_next(session, "w1").id == second_id

    with Session(engine) as session:
        running = runs.request_cancel(session, alice, second_id)
        assert running.status == "running" and running.cancel_requested is True

    with Session(engine) as session:
        run = session.get(AgentRun, second_id)
        assert runs.should_stop(session, run) is True
        runs.transition(session, run, "cancelled", result={"side_effects": []})
    finished = load(engine, second_id)
    assert finished.status == "cancelled" and finished.finished_at is not None
    assert '"side_effects"' in finished.result

    with pytest.raises(AgentRuntimeError) as foreign:
        with Session(engine) as session:
            runs.request_cancel(session, alice + 1000, second_id)
    assert foreign.value.code == "not_found"


def test_waiting_approval_releases_lease_and_requeues_on_decision(db):
    engine, alice = db
    with Session(engine) as session:
        session_id = service.create_session(session, alice).id
        enqueue(session, alice, session_id)
        run = runs.claim_next(session, "w1")
        run_id = run.id
        waiting = runs.transition(session, run, "waiting_approval")
        assert waiting.lease_owner == "" and waiting.lease_expires_at is None
        assert runs.claim_next(session, "w1") is None, "等待审批的 run 不会被领取"

        with pytest.raises(AgentRuntimeError) as direct:
            runs.transition(session, waiting, "running")
        assert direct.value.code == "invalid_transition"

        requeued = runs.transition(session, waiting, "queued")
        assert requeued.status == "queued"
        assert runs.claim_next(session, "w2").id == run_id

    with Session(engine) as session:
        waiting = runs.transition(session, session.get(AgentRun, run_id), "waiting_approval")
        runs.transition(session, waiting, "cancelled", result={"side_effects": [], "approval": "rejected"})
    assert load(engine, run_id).status == "cancelled"


def test_deadline_sweep_fails_queued_runs_that_can_no_longer_start(db):
    engine, alice = db
    with Session(engine) as session:
        session_id = service.create_session(session, alice).id
        run = enqueue(session, alice, session_id)[0]
        run.deadline_at = utcnow() - timedelta(seconds=1)
        session.add(run)
        session.commit()
        run_id = run.id
        later = enqueue(session, alice, session_id)[0]
        later_id = later.id

    with Session(engine) as session:
        assert runs.fail_missed_deadlines(session) == 1
        assert runs.claim_next(session, "w1").id == later_id

    missed = load(engine, run_id)
    assert missed.status == "failed" and '"deadline_exceeded"' in missed.error and missed.finished_at
    assert load(engine, later_id).status == "running"
