"""审批（设计 §5.2）：R2 工具只生成不可变卡片，人工批准后由 worker 应用。

- payload_hash 覆盖 (action, args)，卡片创建后不可变。
- resource_snapshot 记录预览时受影响资源的内容指纹；批准与应用时各重算一次，
  资源已变化则卡片过期、不写入，run 回队让模型重新出预览。
- 决定与写入分离：API 只改审批状态并把 run 放回队列，真正的题库写入只发生在 worker 的 apply。
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import timedelta

from sqlmodel import Session, select

from mtt.agent_runtime import runs, tools
from mtt.agent_runtime.models import APPROVAL_STATUSES, AgentApproval, AgentArtifact, AgentRun
from mtt.config import settings
from mtt.corpus.maintenance import MaintenanceError
from mtt.corpus.models import Question
from mtt.timeutil import utcnow


class ApprovalError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ApplyResult:
    approval: AgentApproval
    result: dict
    already_applied: bool

    @property
    def status(self) -> str:
        return self.approval.status


def _canonical(action: str, args: dict) -> str:
    return json.dumps({"action": action, "args": args}, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"))


def payload_hash(action: str, args: dict) -> str:
    return hashlib.sha256(_canonical(action, args).encode("utf-8")).hexdigest()


def resource_snapshot(session: Session, owner_id: int, action: str, args: dict) -> str:
    """受影响资源的当前内容指纹：题目取全部内容字段，导入取文件哈希 + 目标题库。"""
    ids: set[int] = set()
    if action == "questions_update":
        ids = {args.get("question_id")}
    elif action == "questions_set_status":
        ids = set(args.get("question_ids") or [])
    parts: list = []
    if ids:
        rows = session.exec(select(Question).where(Question.owner_id == owner_id,
                                                   Question.id.in_(sorted(ids)))).all()
        for question in sorted(rows, key=lambda q: q.id):
            parts.append([question.id, question.status, question.stem, question.answer, question.qtype,
                          question.options, question.explanation, question.source, question.tags,
                          question.difficulty, question.category_id, question.bank_id])
    elif action == "transfer_import_apply":
        artifact = session.get(AgentArtifact, args.get("artifact_id"))
        parts.append(["artifact", artifact.sha256 if artifact is not None else "missing", args.get("bank_id")])
    else:
        parts.append([action, _canonical(action, args)])
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()


def create_approval(session: Session, *, run_id: int, owner_id: int, action: str, args: dict,
                    preview: dict, snapshot: str, model_message: dict | None = None) -> AgentApproval:
    payload = {
        "action": action, "args": args, "preview": preview,
        "source": {"run_id": run_id, "created_at": utcnow().isoformat()},
        "resource_snapshot": snapshot, "model_message": model_message,
    }
    approval = AgentApproval(
        run_id=run_id, owner_id=owner_id, action=action, payload=json.dumps(payload, ensure_ascii=False),
        payload_hash=payload_hash(action, args), risk="R2", status="pending",
        expires_at=utcnow() + timedelta(hours=settings.agent_approval_ttl_hours))
    session.add(approval)
    session.commit()
    session.refresh(approval)
    return approval


def get_approval(session: Session, owner_id: int, approval_id: int) -> AgentApproval:
    approval = session.get(AgentApproval, approval_id)
    if approval is None or approval.owner_id != owner_id:
        raise ApprovalError("not_found", f"审批不存在或不属于当前账号：{approval_id}")
    return approval


def list_approvals(session: Session, owner_id: int, *, status: str | None = None, limit: int = 50) -> list[AgentApproval]:
    stmt = select(AgentApproval).where(AgentApproval.owner_id == owner_id)
    if status is not None:
        if status not in APPROVAL_STATUSES:
            raise ApprovalError("invalid_input", f"status 必须是：{', '.join(APPROVAL_STATUSES)}")
        stmt = stmt.where(AgentApproval.status == status)
    return list(session.exec(stmt.order_by(AgentApproval.id.desc()).limit(limit)).all())


def pending_for_run(session: Session, run_id: int) -> AgentApproval | None:
    """worker 恢复 run 时找等待处理的卡片：已决定但尚未应用的那一张。"""
    stmt = select(AgentApproval).where(AgentApproval.run_id == run_id,
                                        AgentApproval.status.in_(["pending", "approved", "rejected", "expired"]))
    return session.exec(stmt.order_by(AgentApproval.id.desc())).first()


def _requeue(session: Session, run_id: int) -> AgentRun | None:
    run = session.get(AgentRun, run_id)
    if run is None or run.status != "waiting_approval":
        return run
    return runs.transition(session, run, "queued")


def decide(session: Session, owner_id: int, approval_id: int, decision: str) -> tuple[AgentApproval, AgentRun | None]:
    """approve / reject。只改审批状态并让等待中的 run 回队；不写任何题库数据。"""
    approval = get_approval(session, owner_id, approval_id)
    if approval.status != "pending":
        raise ApprovalError("approval_not_pending", f"审批已处理：{approval.status}")
    if decision not in ("approve", "reject"):
        raise ApprovalError("invalid_input", "decision 必须是 approve 或 reject")
    approval.decided_by, approval.decided_at = owner_id, utcnow()
    if decision == "reject":
        approval.status = "rejected"
    else:
        snapshot = json.loads(approval.payload)["resource_snapshot"]
        expired = approval.expires_at is not None and approval.expires_at < utcnow()
        stale = resource_snapshot(session, owner_id, approval.action, json.loads(approval.payload)["args"]) != snapshot
        approval.status = "expired" if (expired or stale) else "approved"
    session.add(approval)
    session.commit()
    session.refresh(approval)
    return approval, _requeue(session, approval.run_id)


def apply_approval(session: Session, owner_id: int, approval: AgentApproval) -> ApplyResult:
    """worker 调用：应用已批准的卡片。重复应用是 no-op；应用前再校验一次资源指纹。"""
    approval = get_approval(session, owner_id, approval.id)
    if approval.status == "applied":
        return ApplyResult(approval, {"already_applied": True}, True)
    if approval.status != "approved":
        raise ApprovalError("approval_not_approved", f"审批当前状态为 {approval.status}，不能应用")
    payload = json.loads(approval.payload)
    if resource_snapshot(session, owner_id, approval.action, payload["args"]) != payload["resource_snapshot"]:
        approval.status = "expired"
        session.add(approval)
        session.commit()
        session.refresh(approval)
        return ApplyResult(approval, {"stale": True, "reason": "资源已变化，请重新预览"}, False)
    tool = tools.REGISTRY.get(approval.action)
    if tool is None or tool.apply is None:
        raise ApprovalError("unknown_tool", f"工具未注册或不可应用：{approval.action}")
    args = tools.build_args(approval.action, payload["args"])
    try:
        result = tool.apply(session, owner_id, args)
    except (MaintenanceError, tools.ToolError) as exc:
        approval.status = "expired"
        session.add(approval)
        session.commit()
        session.refresh(approval)
        return ApplyResult(approval, {"error": {"code": exc.code, "message": exc.message}}, False)
    approval.status = "applied"
    session.add(approval)
    session.commit()
    session.refresh(approval)
    return ApplyResult(approval, result, False)
