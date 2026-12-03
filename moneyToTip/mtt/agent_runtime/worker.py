"""Agent worker：领取 queued run → 执行 LangGraph 图 → 写回复、事件与终态。

worker 是独立进程（设计 D2）：API 只负责入队与查询，模型故障不影响学习接口。
- 每个模型/工具边界检查取消与租约；租约易主后不再改动 run。
- 回复落库、事件与状态迁移在同一事务；崩溃后重跑不会重复写入回复。
- 后台线程按 lease/3 续租，长模型调用不会让租约过期。
"""

import json
import logging
import os
import socket
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from sqlmodel import Session, select

from mtt.agent_runtime import events, runs, service
from mtt.agent_runtime.checkpoint import build_checkpointer, thread_id_for
from mtt.agent_runtime.graph import build_graph
from mtt.agent_runtime.models import AgentMessage, AgentRun
from mtt.agent_runtime.runs import DEFAULT_LEASE_SECONDS
from mtt.agent_runtime.service import AgentRuntimeError
from mtt.config import Settings, settings
from mtt.db import engine as default_engine
from mtt.llm.gateway import ModelError, ModelGateway, get_gateway

log = logging.getLogger("mtt.agent_worker")

HEARTBEAT_FILE = "agent-worker.heartbeat"


def heartbeat_path(data_dir: str | None = None) -> Path:
    return Path(data_dir or settings.data_dir) / HEARTBEAT_FILE


def write_heartbeat(worker_id: str, *, data_dir: str | None = None, now: float | None = None) -> Path:
    """每轮循环写一次；Compose healthcheck 与 `mtt agent-worker --healthcheck` 都读它。"""
    path = heartbeat_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"at": now or time.time(), "worker_id": worker_id}), encoding="utf-8")
    return path


def heartbeat_age(*, data_dir: str | None = None, now: float | None = None) -> float | None:
    """心跳距今秒数；文件缺失或损坏返回 None。"""
    try:
        payload = json.loads(heartbeat_path(data_dir).read_text(encoding="utf-8"))
        return max(0.0, (now or time.time()) - float(payload["at"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def deployment_check(config: Settings = settings, *, data_dir: str | None = None) -> dict:
    """`mtt agent-worker --check`：数据库/checkpointer、模型连通性、心跳文件可写；永不抛错，不输出凭证。"""
    report: dict = {"ok": False, "database": config.database_url.split(":", 1)[0], "checkpoint": "skipped",
                    "model": {"ok": False, "error": "not run"}, "data_dir": "ok"}
    try:
        report["checkpoint"] = "ok" if build_checkpointer(config) is not None else "skipped (sqlite)"
    except Exception as exc:  # noqa: BLE001 - 部署检查要把失败原因带回去
        report["checkpoint"] = f"error: {type(exc).__name__}: {str(exc)[:160]}"
    report["model"] = get_gateway(config).ping()
    try:
        write_heartbeat("deployment-check", data_dir=data_dir)
    except OSError as exc:
        report["data_dir"] = f"error: {exc}"
    report["ok"] = (report["checkpoint"].startswith(("ok", "skipped")) and report["model"]["ok"]
                    and report["data_dir"] == "ok")
    return report


class _LeaseHeartbeat:
    """后台续租线程；租约不再属于本 worker 时置 lost，由执行流在边界检查后停止。"""

    def __init__(self, engine, run_id: int, worker_id: str, lease_seconds: float,
                 on_beat: Callable[[], None] | None = None) -> None:
        self.engine, self.run_id, self.worker_id = engine, run_id, worker_id
        self.lease_seconds, self.on_beat = lease_seconds, on_beat
        self._lost = threading.Event()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="lease-heartbeat", daemon=True)

    @property
    def lost(self) -> bool:
        return self._lost.is_set()

    def __enter__(self) -> "_LeaseHeartbeat":
        self._thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        self._stop.set()
        self._thread.join(timeout=5)

    def _loop(self) -> None:
        interval = max(self.lease_seconds / 3, 0.05)
        while not self._stop.wait(interval):
            try:
                with Session(self.engine) as session:
                    alive = runs.heartbeat(session, self.run_id, self.worker_id,
                                           lease_seconds=self.lease_seconds)
            except Exception:  # noqa: BLE001 - 续租失败按丢租约处理，不能让守护线程死掉
                alive = False
            if not alive:
                self._lost.set()
                return
            if self.on_beat:
                self.on_beat()


class AgentWorker:
    def __init__(self, *, gateway: ModelGateway | None = None, worker_id: str | None = None,
                 engine=default_engine, checkpointer=None, lease_seconds: float = DEFAULT_LEASE_SECONDS,
                 poll_seconds: float = 1.0, max_history: int = 20) -> None:
        self.gateway = gateway or get_gateway()
        self.worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
        self.engine = engine
        self.checkpointer = checkpointer
        self.lease_seconds = lease_seconds
        self.poll_seconds = poll_seconds
        self.max_history = max_history
        self.heartbeats: list[float] = []

    # ---------- 对外 ----------

    def run_forever(self, *, stop: threading.Event | None = None,
                    on_tick: Callable[[], None] | None = None) -> None:
        """阻塞循环；单次异常只记日志，队列不会因为一个坏 run 停摆。每轮结束调用 on_tick（写心跳）。"""
        while stop is None or not stop.is_set():
            try:
                worked = self.run_once()
            except Exception:  # noqa: BLE001
                log.exception("worker %s iteration failed", self.worker_id)
                worked = None
            if on_tick:
                on_tick()
            if worked is None:
                time.sleep(self.poll_seconds)

    def run_once(self) -> int | None:
        """领取一个 run 执行完；返回 run id，队列空返回 None。"""
        with Session(self.engine) as session:
            runs.fail_missed_deadlines(session)
            runs.reclaim_expired_leases(session)
        with Session(self.engine) as session:
            run = runs.claim_next(session, self.worker_id, lease_seconds=self.lease_seconds)
        if run is None:
            return None
        self.execute_run(run.id)
        return run.id

    def execute_run(self, run_id: int) -> AgentRun | None:
        """执行已由本 worker 领取的 run；返回终态 run，租约易主时返回 None。"""
        with _LeaseHeartbeat(self.engine, run_id, self.worker_id, self.lease_seconds,
                             on_beat=lambda: self.heartbeats.append(time.monotonic())) as beat:
            try:
                return self._execute(run_id, beat)
            except ModelError as exc:
                return self._finish(run_id, "failed", error={"code": exc.code, "message": exc.message})
            except Exception as exc:  # noqa: BLE001
                log.exception("run %s crashed in worker %s", run_id, self.worker_id)
                return self._finish(run_id, "failed",
                                    error={"code": "worker_error", "message": str(exc)[:300]})

    # ---------- 内部 ----------

    def _stop_reason(self, session: Session, run: AgentRun) -> str | None:
        """cancelled | state_changed | lease_lost | None。lease_lost 时不能改动 run。"""
        session.refresh(run)
        if run.lease_owner not in ("", self.worker_id):
            return "lease_lost"
        if run.cancel_requested:
            return "cancelled"
        if run.status != "running":
            return "state_changed"
        return None

    def _existing_reply(self, session: Session, run: AgentRun) -> AgentMessage | None:
        stmt = (select(AgentMessage).where(AgentMessage.run_id == run.id, AgentMessage.role == "assistant",
                                           AgentMessage.status == "complete")
                .order_by(AgentMessage.id.desc()))
        return session.exec(stmt).first()

    def _execute(self, run_id: int, beat: _LeaseHeartbeat) -> AgentRun | None:
        with Session(self.engine) as session:
            run = session.get(AgentRun, run_id)
            if run is None:
                return None
            reason = self._stop_reason(session, run)
            if reason == "cancelled":
                return self._finalize(session, run, "cancelled", reason=reason)
            if reason:
                return None
            existing = self._existing_reply(session, run)
            if existing is not None:
                # 上次崩溃在“回复已写、状态未改”之间：不再花模型调用，直接收尾
                return self._finalize(session, run, "succeeded", result={"message_id": existing.id})
            events.record_event(session, run_id, "run.status", {"status": "running", "worker": self.worker_id})
            state = self._initial_state(session, run)
            session.commit()

        graph = build_graph(self.gateway, checkpointer=self.checkpointer)
        outcome = graph.invoke(state, {"configurable": {"thread_id": thread_id_for(run_id)}})

        with Session(self.engine) as session:
            run = session.get(AgentRun, run_id)
            reason = self._stop_reason(session, run)
            if beat.lost:
                return None
            if reason == "cancelled":
                return self._finalize(session, run, "cancelled", reason=reason)
            if reason:
                return None
            reply = str(outcome.get("reply") or "")
            run.intent = str(outcome.get("intent") or "")
            run.model = str(outcome.get("model") or "")
            message = service.append_message(session, run, role="assistant",
                                             parts=[{"type": "text", "text": reply}])
            events.record_event(session, run_id, "message.completed",
                                {"message_id": message.id, "text": reply})
            return self._finalize(session, run, "succeeded", usage=outcome.get("usage"),
                                  result=self._result(outcome, message.id))

    def _initial_state(self, session: Session, run: AgentRun) -> dict:
        history = []
        for message in service.list_messages(session, run.owner_id, run.session_id):
            if message.role not in ("user", "assistant") or message.status != "complete":
                continue
            text = "".join(part.get("text", "") for part in json.loads(message.parts or "[]")
                           if part.get("type") == "text")
            if text:
                history.append({"role": message.role, "content": text})
        return {"run_id": run.id, "mode": run.mode, "history": history[-self.max_history:]}

    @staticmethod
    def _result(outcome: dict, message_id: int) -> dict:
        return {"message_id": message_id, "intent": outcome.get("intent", ""),
                "route_error": outcome.get("route_error", ""), "side_effects": []}

    def _finalize(self, session: Session, run: AgentRun, status: str, *, reason: str | None = None,
                  usage: dict | None = None, result: dict | None = None) -> AgentRun:
        if status == "cancelled":
            result = {**(result or {}), "side_effects": [], "stop_reason": reason}
        events.record_event(session, run.id, "run.status", {"status": status, "stop_reason": reason})
        return runs.transition(session, run, status, usage=usage, result=result)

    def _finish(self, run_id: int, status: str, *, error: dict) -> AgentRun | None:
        try:
            with Session(self.engine) as session:
                run = session.get(AgentRun, run_id)
                if run is None:
                    return None
                reason = self._stop_reason(session, run)
                if reason in ("lease_lost", "state_changed"):
                    return None
                if reason == "cancelled":
                    return self._finalize(session, run, "cancelled", reason=reason)
                events.record_event(session, run_id, "error", error)
                return runs.transition(session, run, status, error=error,
                                       result={"side_effects": [], "error": error["code"]})
        except AgentRuntimeError:
            return None
