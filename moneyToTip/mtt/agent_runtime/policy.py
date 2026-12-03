"""工具策略执行（设计 §5.2、D4）：分类风险，R0/R1 直接执行，R2 只生成审批卡片。

权限在服务端：owner 永远取自 run，模型提供的参数先经严格校验；任何领域错误都转成结构化结果回给模型，
不抛到 worker 顶层。
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import BaseModel
from sqlmodel import Session

from mtt.agent_runtime import approvals, tools
from mtt.agent_runtime.approvals import payload_hash  # noqa: F401  (策略层对外统一入口)
from mtt.agent_runtime.artifacts import ArtifactError
from mtt.agent_runtime.models import AgentApproval
from mtt.corpus.maintenance import MaintenanceError

RISKS = ("R0", "R1", "R2")  # R3 不注册，也就不可能被分类到


@dataclass(frozen=True)
class ToolOutcome:
    name: str
    risk: str
    ok: bool
    result: dict | None = None
    error: dict | None = None
    approval: AgentApproval | None = None
    artifact_ids: list[int] = field(default_factory=list)


def classify(session: Session, owner_id: int, name: str, args: BaseModel) -> str:
    tool = tools.REGISTRY[name]
    risk = tool.risk
    return risk(session, owner_id, args) if isinstance(risk, Callable) else risk


def execute_tool(session: Session, *, owner_id: int, run_id: int, name: str, args: BaseModel,
                 model_message: dict | None = None) -> ToolOutcome:
    try:
        risk = classify(session, owner_id, name, args)
    except MaintenanceError as exc:
        return ToolOutcome(name, "R1", False, error={"code": exc.code, "message": exc.message})
    tool = tools.REGISTRY[name]
    try:
        if risk in ("R0", "R1"):
            result = tool.run(session, owner_id, args)  # type: ignore[misc]
            approval = None
        else:
            preview = tool.preview(session, owner_id, args)  # type: ignore[misc]
            snapshot = approvals.resource_snapshot(session, owner_id, name, args.model_dump())
            approval = approvals.create_approval(
                session, run_id=run_id, owner_id=owner_id, action=name, args=args.model_dump(),
                preview=preview, snapshot=snapshot, model_message=model_message)
            result = {"approval_required": True, "approval_id": approval.id, "risk": "R2", "preview": preview}
    except (MaintenanceError, tools.ToolError, ArtifactError) as exc:
        return ToolOutcome(name, risk, False, error={"code": exc.code, "message": exc.message})
    artifact_id = result.get("artifact_id") if isinstance(result, dict) else None
    return ToolOutcome(name, risk, True, result=result, approval=approval,
                       artifact_ids=[artifact_id] if artifact_id else [])
