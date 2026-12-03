"""Agent 接口（设计 §11）：会话、消息、Run 与 SSE 事件。

全部接口要求当前用户并校验资源归属；SSE 以轮询事件表实现，API 多进程或重启后仍可凭 Last-Event-ID 续传。
"""

import json
import re
import time
from collections.abc import Iterator

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel
from sqlmodel import Session, select

from mtt.agent_runtime import events, runs, service
from mtt.agent_runtime.models import RUN_STATUSES, AgentMessage, AgentRun, AgentSession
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
