"""Run 步骤审计：每次模型调用、工具调用、审批都留一行（设计 §10 agentstep）。"""

import json
import time

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from mtt.agent_runtime.models import STEP_STATUSES, STEP_TYPES, AgentRun, AgentStep
from mtt.agent_runtime.service import AgentRuntimeError


def record_step(session: Session, run: AgentRun, *, type: str, tool: str, status: str,
                args_summary: dict | None = None, artifact_id: int | None = None,
                duration_ms: int | None = None, error: str = "", seq: int | None = None) -> AgentStep:
    """seq 默认取 run.step_count + 1；(run_id, seq) 唯一约束防止重跑时重复写同一步。"""
    if type not in STEP_TYPES:
        raise AgentRuntimeError("invalid_input", f"step type 必须是：{', '.join(STEP_TYPES)}")
    if status not in STEP_STATUSES:
        raise AgentRuntimeError("invalid_input", f"step status 必须是：{', '.join(STEP_STATUSES)}")
    seq = run.step_count + 1 if seq is None else seq
    step = AgentStep(run_id=run.id, seq=seq, type=type, tool=tool,
                     args_summary=json.dumps(args_summary or {}, ensure_ascii=False),
                     artifact_id=artifact_id, status=status, duration_ms=duration_ms,
                     error=(error or "")[:500])
    session.add(step)
    run.step_count = max(run.step_count, seq)
    session.add(run)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise AgentRuntimeError("duplicate_step", f"步骤序号已存在：{seq}") from exc
    session.refresh(step)
    session.refresh(run)
    return step


class StepTimer:
    """with StepTimer() as t: ... → t.duration_ms"""

    def __init__(self) -> None:
        self.started = time.monotonic()

    @property
    def duration_ms(self) -> int:
        return int((time.monotonic() - self.started) * 1000)
