"""Run 状态机与数据库队列：领取、租约、心跳、协作式取消与崩溃接管。

设计 §4.2：queued → running → succeeded | failed | cancelled；running → waiting_approval → queued | cancelled。
等待审批的 run 不持有租约，审批决定后重新入队，由任意 worker 领取。
领取在 Postgres 上用 FOR UPDATE SKIP LOCKED 跳过已被其他 worker 锁住的行；SQLite 依赖
UPDATE ... WHERE status='queued' 的行数校验保证只有一个领取者。
"""

import json
from datetime import datetime, timedelta

from sqlmodel import Session, func, select, update

from mtt.agent_runtime.models import AgentRun
from mtt.agent_runtime.service import AgentRuntimeError, get_run
from mtt.timeutil import utcnow

TERMINAL_STATUSES = frozenset({"succeeded", "failed", "cancelled"})
ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "queued": frozenset({"running", "cancelled"}),
    "running": frozenset({"waiting_approval", "succeeded", "failed", "cancelled"}),
    "waiting_approval": frozenset({"queued", "cancelled"}),
}
DEFAULT_LEASE_SECONDS = 60
_NO_LEASE = frozenset({"waiting_approval", "queued", "succeeded", "failed", "cancelled"})


def transition(session: Session, run: AgentRun, to_status: str, *, error: dict | None = None,
               result: dict | None = None, usage: object | None = None) -> AgentRun:
    """校验并应用状态迁移；终态与离开 running 时打时间戳、释放租约。"""
    if to_status not in ALLOWED_TRANSITIONS.get(run.status, frozenset()):
        raise AgentRuntimeError("invalid_transition", f"运行不能从 {run.status} 变为 {to_status}")
    now = utcnow()
    run.status = to_status
    if to_status == "running" and run.started_at is None:
        run.started_at = now
    if to_status in _NO_LEASE:
        run.lease_owner, run.lease_expires_at, run.heartbeat_at = "", None, None
    if error is not None:
        run.error = json.dumps(error, ensure_ascii=False)
    if result is not None:
        run.result = json.dumps(result, ensure_ascii=False)
    if usage is not None:
        run.usage = usage.as_dict() if hasattr(usage, "as_dict") else json.dumps(usage, ensure_ascii=False)
    if to_status in TERMINAL_STATUSES:
        run.finished_at = now
    session.add(run)
    session.commit()
    session.refresh(run)
    return run


def request_cancel(session: Session, owner_id: int, run_id: int) -> AgentRun:
    """取消：没人持有租约（queued / waiting_approval）时立即终结，否则置标志由 worker 在边界停止。"""
    run = get_run(session, owner_id, run_id)
    if run.status in TERMINAL_STATUSES:
        return run
    run.cancel_requested = True
    if run.status in ("queued", "waiting_approval"):
        return transition(session, run, "cancelled", result={"side_effects": []})
    session.add(run)
    session.commit()
    session.refresh(run)
    return run


def should_stop(session: Session, run: AgentRun, *, worker_id: str | None = None) -> bool:
    """worker 在每个模型/工具边界调用：被取消、状态已变或租约易主都要停。"""
    session.refresh(run)
    if run.cancel_requested or run.status != "running":
        return True
    return worker_id is not None and run.lease_owner != worker_id


def _next_queued_id(session: Session) -> int | None:
    stmt = select(AgentRun.id).where(AgentRun.status == "queued").order_by(AgentRun.id).limit(1)
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)
    return session.exec(stmt).first()


def claim_next(session: Session, worker_id: str, *, lease_seconds: int = DEFAULT_LEASE_SECONDS,
               now: datetime | None = None) -> AgentRun | None:
    """领取最早的 queued run 并写入租约；没有可领取的返回 None。"""
    run_id = _next_queued_id(session)
    if run_id is None:
        session.rollback()
        return None
    now = now or utcnow()
    claimed = session.execute(
        update(AgentRun)
        .where(AgentRun.id == run_id, AgentRun.status == "queued")
        .values(status="running", lease_owner=worker_id, heartbeat_at=now,
                lease_expires_at=now + timedelta(seconds=lease_seconds),
                started_at=func.coalesce(AgentRun.started_at, now)))
    if claimed.rowcount != 1:
        session.rollback()
        return None
    session.commit()
    return session.get(AgentRun, run_id)


def heartbeat(session: Session, run_id: int, worker_id: str, *,
              lease_seconds: int = DEFAULT_LEASE_SECONDS, now: datetime | None = None) -> bool:
    """延长租约；返回 False 表示租约已不属于该 worker（被回收或 run 已结束），必须停止工作。"""
    now = now or utcnow()
    result = session.execute(
        update(AgentRun)
        .where(AgentRun.id == run_id, AgentRun.lease_owner == worker_id, AgentRun.status == "running")
        .values(heartbeat_at=now, lease_expires_at=now + timedelta(seconds=lease_seconds)))
    session.commit()
    return result.rowcount == 1


def reclaim_expired_leases(session: Session, *, now: datetime | None = None) -> int:
    """崩溃接管：租约过期的 running run 回到 queued，保留 started_at 以便重试时计算总耗时。"""
    now = now or utcnow()
    result = session.execute(
        update(AgentRun)
        .where(AgentRun.status == "running", AgentRun.lease_expires_at < now)
        .values(status="queued", lease_owner="", lease_expires_at=None, heartbeat_at=None))
    session.commit()
    return result.rowcount


def fail_missed_deadlines(session: Session, *, now: datetime | None = None) -> int:
    """排队到总时限还没开始的 run 直接失败，避免领取后再无意义地执行。"""
    now = now or utcnow()
    result = session.execute(
        update(AgentRun)
        .where(AgentRun.status == "queued", AgentRun.deadline_at < now)
        .values(status="failed", finished_at=now,
                error=json.dumps({"code": "deadline_exceeded", "message": "排队超过总运行时限"},
                                 ensure_ascii=False)))
    session.commit()
    return result.rowcount
