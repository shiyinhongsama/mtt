"""会话、消息与 Run 的领域服务：API 与 worker 共用。

每个入口都按 owner 校验资源归属（D4）。用户消息以 (session_id, client_message_id) 幂等，
采用“先插入、撞唯一约束后回查”：并发重复请求不会创建第二个 Run，也不依赖先查再插。
"""

import json
from datetime import timedelta

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from mtt.agent_runtime.models import (
    MESSAGE_ROLES,
    MESSAGE_STATUSES,
    SESSION_MODES,
    AgentMessage,
    AgentRun,
    AgentSession,
)
from mtt.config import settings
from mtt.corpus.maintenance import MaintenanceError, owned_bank
from mtt.timeutil import utcnow


class AgentRuntimeError(Exception):
    """领域校验失败；code 稳定供 API 映射状态码，message 面向用户。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def owned_session(session: Session, owner_id: int, session_id: int) -> AgentSession:
    agent_session = session.get(AgentSession, session_id)
    if agent_session is None or agent_session.owner_id != owner_id:
        raise AgentRuntimeError("not_found", f"会话不存在或不属于当前账号：{session_id}")
    return agent_session


def get_run(session: Session, owner_id: int, run_id: int) -> AgentRun:
    run = session.get(AgentRun, run_id)
    if run is None or run.owner_id != owner_id:
        raise AgentRuntimeError("not_found", f"运行不存在或不属于当前账号：{run_id}")
    return run


def create_session(session: Session, owner_id: int, *, title: str = "", mode: str = "auto",
                   bank_id: int | None = None) -> AgentSession:
    """创建会话；固定题库必须属于当前账号。"""
    if mode not in SESSION_MODES:
        raise AgentRuntimeError("invalid_input", f"mode 必须是：{', '.join(SESSION_MODES)}")
    if bank_id is not None:
        try:
            owned_bank(session, owner_id, bank_id)
        except MaintenanceError as exc:
            raise AgentRuntimeError(exc.code, exc.message) from exc
    agent_session = AgentSession(owner_id=owner_id, title=title.strip(), mode=mode, bank_id=bank_id)
    session.add(agent_session)
    session.commit()
    session.refresh(agent_session)
    return agent_session


def archive_session(session: Session, owner_id: int, session_id: int) -> AgentSession:
    """归档只标记时间，不删除消息与运行记录。"""
    agent_session = owned_session(session, owner_id, session_id)
    agent_session.archived_at = utcnow()
    agent_session.updated_at = agent_session.archived_at
    session.add(agent_session)
    session.commit()
    session.refresh(agent_session)
    return agent_session


def list_sessions(session: Session, owner_id: int, *, include_archived: bool = False) -> list[AgentSession]:
    stmt = select(AgentSession).where(AgentSession.owner_id == owner_id)
    if not include_archived:
        stmt = stmt.where(AgentSession.archived_at == None)  # noqa: E711
    return list(session.exec(stmt.order_by(AgentSession.id)).all())


def post_message(session: Session, owner_id: int, session_id: int, *, client_message_id: str,
                 parts: list[dict], mode: str | None = None) -> tuple[AgentMessage, AgentRun | None, bool]:
    """幂等地创建用户消息和 queued Run；重放返回原记录与 created=False。

    唯一约束冲突说明同一条消息已被接受，此时回滚新建的 Run 并回查；其他完整性错误如实上抛。
    """
    client_message_id = client_message_id.strip()
    if not client_message_id:
        raise AgentRuntimeError("invalid_input", "client_message_id 不能为空")
    agent_session = owned_session(session, owner_id, session_id)
    if agent_session.archived_at is not None:
        raise AgentRuntimeError("session_archived", "会话已归档，不能继续发送消息")

    run = AgentRun(owner_id=owner_id, session_id=session_id, mode=mode or agent_session.mode,
                   max_steps=settings.agent_max_steps,
                   deadline_at=utcnow() + timedelta(seconds=settings.agent_run_timeout_seconds))
    session.add(run)
    session.flush()
    message = AgentMessage(
        session_id=session_id, run_id=run.id, role="user",
        parts=json.dumps(parts, ensure_ascii=False),
        client_message_id=client_message_id, status="complete",
    )
    session.add(message)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        existing = session.exec(select(AgentMessage).where(
            AgentMessage.session_id == session_id,
            AgentMessage.client_message_id == client_message_id)).first()
        if existing is None:
            raise
        linked = session.get(AgentRun, existing.run_id) if existing.run_id else None
        return existing, linked, False
    session.refresh(run)
    session.refresh(message)
    return message, run, True


def append_message(session: Session, run: AgentRun, *, role: str, parts: list[dict],
                   status: str = "complete") -> AgentMessage:
    """worker 写入 assistant/tool 消息；run 须先经 get_run 校验归属。"""
    if role not in MESSAGE_ROLES:
        raise AgentRuntimeError("invalid_input", f"role 必须是：{', '.join(MESSAGE_ROLES)}")
    if status not in MESSAGE_STATUSES:
        raise AgentRuntimeError("invalid_input", f"status 必须是：{', '.join(MESSAGE_STATUSES)}")
    message = AgentMessage(session_id=run.session_id, run_id=run.id, role=role, status=status,
                           parts=json.dumps(parts, ensure_ascii=False))
    session.add(message)
    session.commit()
    session.refresh(message)
    return message


def list_messages(session: Session, owner_id: int, session_id: int) -> list[AgentMessage]:
    owned_session(session, owner_id, session_id)
    return list(session.exec(select(AgentMessage).where(AgentMessage.session_id == session_id)
                             .order_by(AgentMessage.id)).all())
