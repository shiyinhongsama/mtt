"""事件落库与按 Last-Event-ID 读取；SSE 与任务中心共用。

record_event 只 flush 不 commit：调用方把它和状态迁移放在同一事务里提交，
SSE 读到终态时事件一定已经全部落库，不会漏掉最后一帧。
"""

import json

from sqlmodel import Session, select

from mtt.agent_runtime.models import AgentEvent
from mtt.agent_runtime.service import get_run


def record_event(session: Session, run_id: int, type: str, data: dict) -> AgentEvent:
    event = AgentEvent(run_id=run_id, type=type, data=json.dumps(data, ensure_ascii=False))
    session.add(event)
    session.flush()
    return event


def events_since(session: Session, owner_id: int, run_id: int, *, after_id: int = 0,
                 limit: int = 500) -> list[AgentEvent]:
    """按 id 升序返回 run_id 下 id 大于 after_id 的事件；先校验 run 归属。"""
    get_run(session, owner_id, run_id)
    stmt = (select(AgentEvent).where(AgentEvent.run_id == run_id, AgentEvent.id > after_id)
            .order_by(AgentEvent.id).limit(limit))
    return list(session.exec(stmt).all())
