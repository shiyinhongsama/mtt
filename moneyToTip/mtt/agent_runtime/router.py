"""Agent 接口（设计 §11）：会话、消息、Run 与 SSE 事件。

全部接口要求当前用户并校验资源归属；SSE 以轮询事件表实现，API 多进程或重启后仍可凭 Last-Event-ID 续传。
"""

import json
import re
import time
from collections.abc import Iterator

from fastapi import APIRouter, Depends, Header, HTTPException, Query, UploadFile, File, Form
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from mtt.agent_runtime import approvals, artifacts, documents, events, generation, runs, service
from mtt.agent_runtime.approvals import ApprovalError
from mtt.agent_runtime.artifacts import ArtifactError, max_upload_bytes
from mtt.agent_runtime.graph import Intent
from mtt.agent_runtime.models import RUN_STATUSES, AgentApproval, AgentArtifact, AgentMessage, AgentRun, AgentSession, AgentStep
from mtt.config import settings
from mtt.llm.gateway import ModelError, get_gateway
from mtt.agent_runtime.service import AgentRuntimeError
from mtt.db import engine, get_session
from mtt.deps import get_current_user
from mtt.identity.models import User
from mtt.timeutil import utcnow

router = APIRouter(prefix="/agent", tags=["agent"])

_STATUS_BY_CODE = {
    "not_found": 404, "bank_not_found": 404, "category_not_found": 404,
    "invalid_input": 422, "session_archived": 409, "invalid_transition": 409,
}


def install_exception_handlers(app) -> None:
    @app.exception_handler(AgentRuntimeError)
    async def _agent_error(_request, exc: AgentRuntimeError) -> JSONResponse:
        return JSONResponse(status_code=_STATUS_BY_CODE.get(exc.code, 400),
                            content={"detail": {"code": exc.code, "message": exc.message}})

    @app.exception_handler(ApprovalError)
    async def _approval_error(_request, exc: ApprovalError) -> JSONResponse:
        status = {"not_found": 404, "approval_not_pending": 409, "approval_not_approved": 409,
                  "invalid_input": 422}.get(exc.code, 400)
        return JSONResponse(status_code=status, content={"detail": {"code": exc.code, "message": exc.message}})

    @app.exception_handler(ArtifactError)
    async def _artifact_error(_request, exc: ArtifactError) -> JSONResponse:
        status = {"not_found": 404, "artifact_missing": 410, "artifact_corrupted": 410}.get(exc.code, 400)
        return JSONResponse(status_code=status, content={"detail": {"code": exc.code, "message": exc.message}})

    @app.exception_handler(documents.DocumentError)
    async def _document_error(_request, exc: documents.DocumentError) -> JSONResponse:
        status = 404 if exc.code == "not_found" else 422
        return JSONResponse(status_code=status, content={"detail": {"code": exc.code, "message": exc.message}})

    @app.exception_handler(ModelError)
    async def _model_error(_request, exc: ModelError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": {"code": exc.code, "message": exc.message}})


class SessionCreate(BaseModel):
    title: str = ""
    mode: str = "auto"
    bank_id: int | None = None


class SessionPatch(BaseModel):
    title: str | None = None
    archived: bool | None = None


class MessageCreate(BaseModel):
    client_message_id: str
    content: str = ""


# ---------- 序列化 ----------

def _text(parts: list[dict]) -> str:
    return "".join(part.get("text", "") for part in parts if part.get("type") == "text")


def session_out(agent_session: AgentSession) -> dict:
    return {"id": agent_session.id, "title": agent_session.title, "mode": agent_session.mode,
            "bank_id": agent_session.bank_id, "summary": agent_session.summary,
            "archived_at": agent_session.archived_at, "created_at": agent_session.created_at,
            "updated_at": agent_session.updated_at}


def message_out(message: AgentMessage) -> dict:
    parts = json.loads(message.parts or "[]")
    return {"id": message.id, "session_id": message.session_id, "run_id": message.run_id,
            "role": message.role, "content": _text(parts), "parts": parts,
            "client_message_id": message.client_message_id, "status": message.status,
            "created_at": message.created_at}


def run_out(run: AgentRun | None) -> dict | None:
    if run is None:
        return None
    return {"id": run.id, "session_id": run.session_id, "status": run.status, "intent": run.intent,
            "mode": run.mode, "model": run.model, "max_steps": run.max_steps,
            "step_count": run.step_count, "usage": json.loads(run.usage or "{}"),
            "result": json.loads(run.result or "{}"), "error": json.loads(run.error or "{}"),
            "cancel_requested": run.cancel_requested, "deadline_at": run.deadline_at,
            "created_at": run.created_at, "started_at": run.started_at, "finished_at": run.finished_at}


# ---------- Sessions ----------

@router.post("/sessions", status_code=201)
def create_session(payload: SessionCreate, user: User = Depends(get_current_user),
                   session: Session = Depends(get_session)) -> dict:
    return session_out(service.create_session(session, user.id, title=payload.title,
                                               mode=payload.mode, bank_id=payload.bank_id))


@router.get("/sessions")
def list_sessions(include_archived: bool = False, user: User = Depends(get_current_user),
                  session: Session = Depends(get_session)) -> list[dict]:
    return [session_out(item) for item in service.list_sessions(session, user.id,
                                                                 include_archived=include_archived)]


@router.get("/sessions/{session_id}")
def read_session(session_id: int, user: User = Depends(get_current_user),
                 session: Session = Depends(get_session)) -> dict:
    return session_out(service.owned_session(session, user.id, session_id))


@router.patch("/sessions/{session_id}")
def patch_session(session_id: int, payload: SessionPatch, user: User = Depends(get_current_user),
                  session: Session = Depends(get_session)) -> dict:
    agent_session = service.owned_session(session, user.id, session_id)
    if payload.title is not None:
        agent_session.title = payload.title.strip()
        agent_session.updated_at = utcnow()
    if payload.archived is True and agent_session.archived_at is None:
        agent_session = service.archive_session(session, user.id, session_id)
    elif payload.archived is False and agent_session.archived_at is not None:
        agent_session.archived_at = None
        agent_session.updated_at = utcnow()
    session.add(agent_session)
    session.commit()
    session.refresh(agent_session)
    return session_out(agent_session)


@router.get("/sessions/{session_id}/messages")
def list_messages(session_id: int, user: User = Depends(get_current_user),
                  session: Session = Depends(get_session)) -> list[dict]:
    return [message_out(item) for item in service.list_messages(session, user.id, session_id)]


@router.post("/sessions/{session_id}/messages", status_code=201)
def post_message(session_id: int, payload: MessageCreate, response: Response,
                 user: User = Depends(get_current_user), session: Session = Depends(get_session)) -> dict:
    message, run, created = service.post_message(
        session, user.id, session_id, client_message_id=payload.client_message_id,
        parts=[{"type": "text", "text": payload.content}])
    if not created:
        response.status_code = 200
    return {"created": created, "message": message_out(message), "run": run_out(run)}


# ---------- Runs ----------

@router.get("/runs")
def list_runs(status: str | None = None, session_id: int | None = None, limit: int = Query(50, ge=1, le=200),
              offset: int = Query(0, ge=0), user: User = Depends(get_current_user),
              session: Session = Depends(get_session)) -> list[dict]:
    if status is not None and status not in RUN_STATUSES:
        raise HTTPException(422, f"status 必须是：{', '.join(RUN_STATUSES)}")
    filters = [AgentRun.owner_id == user.id]
    if status is not None:
        filters.append(AgentRun.status == status)
    if session_id is not None:
        service.owned_session(session, user.id, session_id)
        filters.append(AgentRun.session_id == session_id)
    rows = session.exec(select(AgentRun).where(*filters).order_by(AgentRun.id.desc())
                        .limit(limit).offset(offset)).all()
    return [run_out(run) for run in rows]  # type: ignore[misc]


@router.get("/runs/{run_id}")
def get_run(run_id: int, user: User = Depends(get_current_user),
            session: Session = Depends(get_session)) -> dict:
    return run_out(service.get_run(session, user.id, run_id))  # type: ignore[return-value]


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: int, user: User = Depends(get_current_user),
               session: Session = Depends(get_session)) -> dict:
    return run_out(runs.request_cancel(session, user.id, run_id))  # type: ignore[return-value]


# ---------- Run 详情时间线（Console 任务中心） ----------

def step_out(step: AgentStep) -> dict:
    return {"id": step.id, "seq": step.seq, "type": step.type, "tool": step.tool,
            "args_summary": json.loads(step.args_summary or "{}"), "artifact_id": step.artifact_id,
            "status": step.status, "duration_ms": step.duration_ms, "error": step.error,
            "created_at": step.created_at}


@router.get("/runs/{run_id}/timeline")
def run_timeline(run_id: int, user: User = Depends(get_current_user),
                 session: Session = Depends(get_session)) -> dict:
    """任务详情一次拿全：run + 步骤审计 + 事件时间线（服务端状态，不靠前端猜测）。"""
    run = service.get_run(session, user.id, run_id)
    step_rows = session.exec(select(AgentStep).where(AgentStep.run_id == run_id)
                             .order_by(AgentStep.seq)).all()
    event_rows = events.events_since(session, user.id, run_id)
    return {"run": run_out(run), "steps": [step_out(s) for s in step_rows],
            "events": [{"id": e.id, "type": e.type, "data": json.loads(e.data or "{}"),
                        "created_at": e.created_at} for e in event_rows]}


# ---------- 模型与服务（P0：配置只读 + 连接测试，Key 永不出现） ----------

@router.get("/model/status")
def model_status(user: User = Depends(get_current_user)) -> dict:
    return {"configured": bool(settings.model_api_key),
            "base_url": settings.model_base_url or "https://api.openai.com/v1",
            "model": settings.model_name or "gpt-4o-mini",
            "structured_mode": settings.model_structured_mode,
            "generation_max_count": settings.agent_generation_max_count,
            "document_max_upload_bytes": settings.agent_document_max_upload_bytes,
            }


@router.post("/model/test")
def model_test(user: User = Depends(get_current_user)) -> dict:
    """连接测试：ping、结构化输出、工具调用各自如实报告；永不抛错、永不含 Key。"""
    gateway = get_gateway()
    report: dict = {"ping": gateway.ping()}
    try:
        result = gateway.structured([{"role": "user", "content": "你好"}], Intent)
        report["structured"] = {"ok": True, "intent": result.intent, "confidence": result.confidence}
    except ModelError as exc:
        report["structured"] = {"ok": False, "error": str(exc)}
    try:
        from mtt.agent_runtime.tools import tool_schemas
        completion = gateway.complete([{"role": "user", "content": "请调用 banks_list 工具列出我的题库"}],
                                      tools=tool_schemas(), tool_choice="auto", max_tokens=200)
        if completion.tool_calls:
            report["tools"] = {"ok": True, "tool": completion.tool_calls[0].name}
        else:
            report["tools"] = {"ok": False, "error": "模型没有返回 tool_calls，可能不支持工具调用"}
    except ModelError as exc:
        report["tools"] = {"ok": False, "error": str(exc)}
    report["ok"] = bool(report["ping"].get("ok")) and report["structured"]["ok"] and report["tools"]["ok"]
    return report


# ---------- Documents & generated candidates ----------

@router.post("/documents", status_code=201)
async def upload_document(file: UploadFile = File(...), title: str = Form(""),
                          user: User = Depends(get_current_user),
                          session: Session = Depends(get_session)) -> dict:
    """上传并解析 Markdown/TXT/PDF/DOCX，返回可出题的文档版本与质量报告。"""
    filename = file.filename or "document"
    content = await file.read(max_upload_bytes() + 1)
    if not content:
        raise HTTPException(422, "文件不能为空")
    if len(content) > max_upload_bytes():
        raise HTTPException(413, f"文件不能超过 {max_upload_bytes()} 字节")
    artifact = artifacts.store(session, user.id, type="document_raw", filename=filename,
                               content=content, mime=file.content_type or "application/octet-stream")
    document, _version = documents.create_document(session, user.id, artifact,
                                                   title=title.strip() or filename)
    return documents.document_out(session, document)


@router.get("/documents")
def list_documents(user: User = Depends(get_current_user),
                   session: Session = Depends(get_session)) -> list[dict]:
    return documents.list_documents(session, user.id)


@router.get("/documents/{document_id}")
def read_document(document_id: int, user: User = Depends(get_current_user),
                  session: Session = Depends(get_session)) -> dict:
    return documents.document_out(session, documents.owned_document(session, user.id, document_id))


@router.get("/documents/{document_id}/blocks")
def read_document_blocks(document_id: int, user: User = Depends(get_current_user),
                         session: Session = Depends(get_session)) -> list[dict]:
    document = documents.owned_document(session, user.id, document_id)
    if not document.current_version_id:
        raise HTTPException(422, "文档还没有可用的解析版本")
    return documents.list_blocks(session, user.id, document.current_version_id)


class GenerateRequest(BaseModel):
    count: int = Field(default=10, ge=1)
    bank_id: int | None = None


@router.post("/documents/{document_id}/generate", status_code=201)
def generate_document_questions(document_id: int, payload: GenerateRequest,
                                user: User = Depends(get_current_user),
                                session: Session = Depends(get_session)) -> dict:
    """创建文档出题 Run；由独立 worker 生成候选，不直接写 active 题。"""
    document = documents.owned_document(session, user.id, document_id)
    if payload.count > settings.agent_generation_max_count:
        raise HTTPException(422, f"单次最多生成 {settings.agent_generation_max_count} 道面试题")
    version = documents.owned_version(session, user.id, document.current_version_id)
    if version.status != "ready":
        raise HTTPException(422, "文档没有可提取文本，请先 OCR 或上传文本型文档")
    agent_session = service.create_session(
        session, user.id, title=f"文档出题 · {document.title}", mode="generate", bank_id=payload.bank_id)
    message, run, _created = service.post_message(
        session, user.id, agent_session.id, client_message_id=f"document-{document.id}-generate",
        parts=[{"type": "text", "text": f"根据文档《{document.title}》生成 {payload.count} 道面试题"}],
        mode="generate")
    run.intent = "generate_questions"
    run.result = json.dumps({"document_version_id": version.id, "count": payload.count,
                             "bank_id": payload.bank_id}, ensure_ascii=False)
    session.add(run)
    session.commit()
    return {"run": run_out(run), "document": documents.document_out(session, document)}


@router.get("/candidates")
def list_generated_candidates(run_id: int | None = None, status: str | None = None,
                              user: User = Depends(get_current_user),
                              session: Session = Depends(get_session)) -> list[dict]:
    return generation.list_candidates(session, user.id, run_id=run_id, status=status)


@router.patch("/candidates/{candidate_id}")
def edit_generated_candidate(candidate_id: int, payload: dict,
                             user: User = Depends(get_current_user),
                             session: Session = Depends(get_session)) -> dict:
    return generation.edit_candidate(session, user.id, candidate_id, payload)


@router.post("/candidates/{candidate_id}/accept")
def accept_generated_candidate(candidate_id: int, user: User = Depends(get_current_user),
                               session: Session = Depends(get_session)) -> dict:
    return generation.accept_candidate(session, user.id, candidate_id)


@router.post("/candidates/{candidate_id}/reject")
def reject_generated_candidate(candidate_id: int, user: User = Depends(get_current_user),
                               session: Session = Depends(get_session)) -> dict:
    return generation.reject_candidate(session, user.id, candidate_id)


# ---------- Approvals ----------

def approval_out(approval: AgentApproval) -> dict:
    payload = json.loads(approval.payload or "{}")
    return {"id": approval.id, "run_id": approval.run_id, "action": approval.action,
            "args": payload.get("args"), "preview": payload.get("preview"),
            "payload_hash": approval.payload_hash, "risk": approval.risk, "status": approval.status,
            "expires_at": approval.expires_at, "decided_by": approval.decided_by,
            "decided_at": approval.decided_at, "created_at": approval.created_at}


@router.get("/approvals")
def list_approvals(status: str | None = None, limit: int = Query(50, ge=1, le=200),
                   user: User = Depends(get_current_user),
                   session: Session = Depends(get_session)) -> list[dict]:
    return [approval_out(item) for item in approvals.list_approvals(session, user.id, status=status, limit=limit)]


@router.get("/approvals/{approval_id}")
def read_approval(approval_id: int, user: User = Depends(get_current_user),
                  session: Session = Depends(get_session)) -> dict:
    return approval_out(approvals.get_approval(session, user.id, approval_id))


def _decide(approval_id: int, decision: str, user: User, session: Session) -> dict:
    approval, run = approvals.decide(session, user.id, approval_id, decision)
    return {"approval": approval_out(approval), "run": run_out(run)}


@router.post("/approvals/{approval_id}/approve")
def approve(approval_id: int, user: User = Depends(get_current_user),
            session: Session = Depends(get_session)) -> dict:
    """批准只改变审批状态并让 run 回队；真正的写入由 worker 在应用时完成。"""
    return _decide(approval_id, "approve", user, session)


@router.post("/approvals/{approval_id}/reject")
def reject(approval_id: int, user: User = Depends(get_current_user),
           session: Session = Depends(get_session)) -> dict:
    return _decide(approval_id, "reject", user, session)


# ---------- Artifacts ----------

UPLOAD_SUFFIXES = {"json", "csv", "tsv", "txt"}


def artifact_out(artifact: AgentArtifact) -> dict:
    from mtt.agent_runtime.tools import safe_name
    return {"id": artifact.id, "type": artifact.type, "filename": safe_name(artifact),
            "mime": artifact.mime, "size": artifact.size, "sha256": artifact.sha256,
            "download_url": f"/api/v1/agent/artifacts/{artifact.id}", "created_at": artifact.created_at}


@router.post("/artifacts", status_code=201)
async def upload_artifact(file: UploadFile = File(...), user: User = Depends(get_current_user),
                          session: Session = Depends(get_session)) -> dict:
    """上传题库导入文件（JSON/CSV/TSV/TXT，大小不超过配置上限）；只存文件，不导入。"""
    filename = file.filename or ""
    suffix = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if suffix not in UPLOAD_SUFFIXES:
        raise HTTPException(422, f"只支持：{', '.join(sorted(UPLOAD_SUFFIXES))}")
    content = await file.read(max_upload_bytes() + 1)
    if not content:
        raise HTTPException(422, "文件不能为空")
    if len(content) > max_upload_bytes():
        raise HTTPException(422, f"文件不能超过 {max_upload_bytes()} 字节")
    artifact = artifacts.store(session, user.id, type="bank_import", filename=filename, content=content,
                               mime=file.content_type or "application/octet-stream")
    return artifact_out(artifact)


@router.get("/artifacts")
def list_artifacts(type: str | None = None, user: User = Depends(get_current_user),
                   session: Session = Depends(get_session)) -> list[dict]:
    return [artifact_out(item) for item in artifacts.list_artifacts(session, user.id, type=type)]


@router.get("/artifacts/{artifact_id}")
def download_artifact(artifact_id: int, user: User = Depends(get_current_user),
                      session: Session = Depends(get_session)) -> Response:
    from urllib.parse import quote
    from mtt.agent_runtime.tools import safe_name
    artifact = artifacts.get_artifact(session, user.id, artifact_id)
    content = artifacts.read_bytes(artifact)
    filename = safe_name(artifact)
    return Response(content=content, media_type=artifact.mime,
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})


# ---------- Events (SSE) ----------

def _sse_frame(event_id: int, type: str, data: str) -> str:
    return f"id: {event_id}\nevent: {type}\ndata: {data}\n\n"


def _event_stream(owner_id: int, run_id: int, after_id: int,
                  max_seconds: float | None, poll_seconds: float) -> Iterator[str]:
    yield ": connected\n\n"
    last_id, started, last_ping = after_id, time.monotonic(), time.monotonic()
    while True:
        with Session(engine) as db:
            try:
                # 先读状态再读事件：worker 把事件与终态放在同一事务提交，这个顺序不会漏最后一帧
                status = service.get_run(db, owner_id, run_id).status
                batch = events.events_since(db, owner_id, run_id, after_id=last_id)
            except AgentRuntimeError:
                return
        for event in batch:
            last_id = event.id
            yield _sse_frame(event.id, event.type, event.data)
        if status in runs.TERMINAL_STATUSES and not batch:
            yield f"event: close\ndata: {json.dumps({'status': status})}\n\n"
            return
        now = time.monotonic()
        if max_seconds is not None and now - started >= max_seconds:
            return
        if not batch and now - last_ping >= poll_seconds:
            yield ": ping\n\n"
            last_ping = now
        time.sleep(poll_seconds)


@router.get("/runs/{run_id}/events")
def run_events(run_id: int, after: int = Query(0, ge=0),
               last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
               max_seconds: float | None = Query(None, gt=0, le=3600),
               poll_seconds: float = Query(1.0, gt=0, le=30),
               user: User = Depends(get_current_user),
               session: Session = Depends(get_session)) -> StreamingResponse:
    service.get_run(session, user.id, run_id)
    header_id = int(last_event_id) if last_event_id and re.fullmatch(r"\d+", last_event_id) else 0
    stream = _event_stream(user.id, run_id, max(after, header_id), max_seconds, poll_seconds)
    return StreamingResponse(stream, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
