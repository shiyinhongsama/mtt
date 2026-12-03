"""agent_runtime.worker：领取 → LangGraph 图 → 持久化回复 → 终态；协作式取消、崩溃接管、心跳。

全部用 FakeGateway，不访问网络；checkpointer 用 InMemorySaver 以便在 SQLite 下跑图。
"""

import json
import time
from datetime import timedelta
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlmodel import Session, create_engine, select, update

import mtt.db
from mtt.agent_runtime import events, runs, service
from mtt.agent_runtime.models import AgentRun
from mtt.agent_runtime.worker import AgentWorker
from mtt.identity.service import create_user
from mtt.llm.gateway import ModelHTTPError, Completion, Usage
from mtt.timeutil import utcnow


class FakeGateway:
    """记录调用次数；可编程地在 complete 期间执行钩子（模拟慢模型、中途取消、崩溃）。"""

    def __init__(self, reply: str = "你好，有什么可以帮你？", intent: str = "chitchat"):
        self.reply, self.intent = reply, intent
        self.complete_calls: list[list[dict]] = []
        self.structured_calls = 0
        self.fail_complete: Exception | None = None
        self.fail_structured: Exception | None = None
        self.on_complete=None
        self.api_key = "sk-sentinel-must-never-leak-into-state"

    def complete(self, messages, **kwargs):
        self.complete_calls.append(messages)
        if self.fail_complete:
            raise self.fail_complete
        if self.on_complete:
            self.on_complete()
        return Completion(text=self.reply, tool_calls=[], usage=Usage(12, 5), model="fake",
                          finish_reason="stop")

    def structured(self, messages, schema, **kwargs):
        self.structured_calls += 1
        if self.fail_structured:
            raise self.fail_structured
        return schema(intent=self.intent, confidence=0.93)

    def ping(self):
        return {"ok": True, "model": "fake", "latency_ms": 1}


@pytest.fixture
def db(tmp_path: Path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'worker.db'}")
    monkeypatch.setattr(mtt.db, "engine", engine)
    mtt.db.run_migrations()
    with Session(engine) as session:
        alice, _ = create_user(session, "alice", password="local-test-password")
        alice_id = alice.id
    return engine, alice_id


def make_worker(engine, gateway, **kwargs) -> AgentWorker:
    return AgentWorker(gateway=gateway, worker_id=kwargs.pop("worker_id", "w1"), engine=engine,
                       checkpointer=kwargs.pop("checkpointer", InMemorySaver()), **kwargs)


def enqueue(engine, owner_id, content="你好", mode="auto") -> tuple[int, int]:
    with Session(engine) as session:
        session_id = service.create_session(session, owner_id, mode=mode).id
        run = service.post_message(session, owner_id, session_id, client_message_id=f"c-{time.time_ns()}",
                                   parts=[{"type": "text", "text": content}])[1]
        return session_id, run.id


def load(engine, model, key_id):
    with Session(engine) as session:
        return session.get(model, key_id)


def event_types(engine, run_id) -> list[str]:
    with Session(engine) as session:
        return [e.type for e in session.exec(select(events.AgentEvent).where(
            events.AgentEvent.run_id == run_id).order_by(events.AgentEvent.id)).all()]


def test_worker_executes_queued_run_end_to_end(db):
    engine, alice = db
    gateway = FakeGateway(reply="你的「Python 基础」题库里有 3 道题。")
    session_id, run_id = enqueue(engine, alice, content="我的题库有几题？")

    assert make_worker(engine, gateway).run_once() == run_id
    assert make_worker(engine, gateway).run_once() is None, "队列空了就返回 None"

    run = load(engine, AgentRun, run_id)
    assert run.status == "succeeded" and run.started_at and run.finished_at
    assert run.intent == "chitchat" and run.model == "fake" and json.loads(run.usage) == {
        "input_tokens": 12, "output_tokens": 5, "total_tokens": 17}
    result = json.loads(run.result)
    assert result["side_effects"] == [] and result["message_id"]

    with Session(engine) as session:
        messages = service.list_messages(session, alice, session_id)
    assert [m.role for m in messages] == ["user", "assistant"]
    assert json.loads(messages[1].parts)[0]["text"] == "你的「Python 基础」题库里有 3 道题。"
    assert messages[1].run_id == run_id and messages[1].status == "complete"

    assert event_types(engine, run_id) == ["run.status", "message.completed", "run.status"]
    assert gateway.structured_calls == 1
    assert len(gateway.complete_calls[0]) == 2, "system + 本轮用户消息"
    assert gateway.complete_calls[0][0]["role"] == "system" and "不可信" in gateway.complete_calls[0][0]["content"]


def test_explicit_mode_skips_routing_and_route_failure_degrades_to_general_qa(db):
    engine, alice = db
    gateway = FakeGateway(intent="bank_manage")
    enqueue(engine, alice, content="列出题库", mode="manage")
    make_worker(engine, gateway).run_once()
    assert gateway.structured_calls == 0, "显式模式是确定性信号，不再花一次模型调用去分类"

    gateway.fail_structured = ModelHTTPError("模型服务返回 400：response_format not supported")
    _, run_id = enqueue(engine, alice, content="列出题库", mode="auto")
    make_worker(engine, gateway).run_once()
    run = load(engine, AgentRun, run_id)
    assert run.status == "succeeded", "路由失败不能阻塞回答"
    assert run.intent == "general_qa" and "response_format" in json.loads(run.result)["route_error"]


def test_model_failure_fails_run_with_stable_error_and_queue_keeps_draining(db):
    engine, alice = db
    gateway = FakeGateway()
    gateway.fail_complete = ModelHTTPError("模型服务返回 503：overloaded")
    _, failing = enqueue(engine, alice)
    gateway_fail = gateway
    make_worker(engine, gateway_fail).run_once()
    failed = load(engine, AgentRun, failing)
    assert failed.status == "failed" and json.loads(failed.error)["code"] == "model_http"
    assert event_types(engine, failing) == ["run.status", "error"]

    healthy = FakeGateway()
    _, next_run = enqueue(engine, alice)
    make_worker(engine, healthy).run_once()
    assert load(engine, AgentRun, next_run).status == "succeeded"


def test_cancel_before_start_skips_model_and_cancel_during_call_discards_reply(db):
    engine, alice = db
    gateway = FakeGateway()
    _, early = enqueue(engine, alice)
    with Session(engine) as session:
        runs.request_cancel(session, alice, early)
    make_worker(engine, gateway).run_once()
    assert load(engine, AgentRun, early).status == "cancelled" and gateway.complete_calls == []

    _, during = enqueue(engine, alice)
    gateway.on_complete = lambda: _cancel(engine, alice, during)
    make_worker(engine, gateway).run_once()
    run = load(engine, AgentRun, during)
    assert run.status == "cancelled" and json.loads(run.result)["side_effects"] == []
    with Session(engine) as session:
        assert [m.role for m in service.list_messages(session, alice, run.session_id)] == ["user"], \
            "取消后到达的回复不得落库"
    assert event_types(engine, during) == ["run.status", "run.status"]


def _cancel(engine, owner_id, run_id):
    with Session(engine) as session:
        runs.request_cancel(session, owner_id, run_id)


def test_takeover_reruns_crashed_run_exactly_once(db):
    engine, alice = db
    gateway = FakeGateway()
    _, run_id = enqueue(engine, alice)

    # 第一个 worker 领取后“崩溃”：租约过期，什么都没写
    with Session(engine) as session:
        dead = runs.claim_next(session, "dead-worker", lease_seconds=30)
        assert dead.id == run_id
    future = utcnow() + timedelta(seconds=31)
    with Session(engine) as session:
        assert runs.reclaim_expired_leases(session, now=future) == 1

    assert make_worker(engine, gateway, worker_id="w2").run_once() == run_id
    run = load(engine, AgentRun, run_id)
    assert run.status == "succeeded" and run.lease_owner == ""

    # 第二种崩溃：回复已写、状态还没来得及改成 succeeded
    _, second = enqueue(engine, alice)
    with Session(engine) as session:
        claimed = runs.claim_next(session, "dead-2", lease_seconds=30)
        service.append_message(session, claimed, role="assistant", parts=[{"type": "text", "text": "已写好的回复"}])
    future = utcnow() + timedelta(seconds=31)
    with Session(engine) as session:
        runs.reclaim_expired_leases(session, now=future)
    gateway.complete_calls.clear()
    make_worker(engine, gateway, worker_id="w3").run_once()
    run = load(engine, AgentRun, second)
    assert run.status == "succeeded" and gateway.complete_calls == [], "已有完整回复就不再花模型调用"
    with Session(engine) as session:
        replies = [m for m in service.list_messages(session, alice, run.session_id) if m.role == "assistant"]
    assert len(replies) == 1 and json.loads(replies[0].parts)[0]["text"] == "已写好的回复"


def test_heartbeat_refreshes_lease_while_model_is_slow(db):
    engine, alice = db
    gateway = FakeGateway()
    _, run_id = enqueue(engine, alice)
    gateway.on_complete = lambda: time.sleep(0.25)
    worker = make_worker(engine, gateway, worker_id="w1", lease_seconds=0.6)
    with Session(engine) as session:
        runs.claim_next(session, "w1", lease_seconds=0.6)
    worker.execute_run(run_id)
    run = load(engine, AgentRun, run_id)
    assert run.status == "succeeded" and run.lease_expires_at is None, "完成后释放租约"
    assert len(worker.heartbeats) >= 1, "模型调用期间至少续租一次"
    assert gateway.complete_calls, "租约有效期间模型调用没有被 lease lost 打断"


def test_worker_loses_lease_stops_without_touching_run(db):
    engine, alice = db
    gateway = FakeGateway()

    def steal():
        with Session(engine) as session:
            session.execute(update(AgentRun).where(AgentRun.id == run_id).values(lease_owner="someone-else"))
            session.commit()

    gateway.on_complete = steal
    _, run_id = enqueue(engine, alice)
    make_worker(engine, gateway).run_once()
    run = load(engine, AgentRun, run_id)
    assert run.status == "running" and run.lease_owner == "someone-else", "租约易主后原 worker 不得再改状态"
    with Session(engine) as session:
        assert [m.role for m in service.list_messages(session, alice, run.session_id)] == ["user"]


def test_model_failure_fails_run_but_learning_api_keeps_working(client, auth, admin):
    """B2 验收：模型故障只让 agent run 失败，复习接口与健康检查照常。"""
    engine = mtt.db.engine
    gateway = FakeGateway()
    gateway.fail_complete = ModelHTTPError("模型服务返回 503：overloaded")
    admin_id, _ = admin
    _, run_id = enqueue(engine, admin_id)

    due_before = client.get("/api/v1/reviews/due", headers=auth)
    worker = make_worker(engine, gateway)
    while worker.run_once() is not None:
        pass  # 把其他 API 测试留下的 queued run 一起排空；它们同样会因模型故障失败

    assert load(engine, AgentRun, run_id).status == "failed"
    assert client.get(f"/api/v1/agent/runs/{run_id}", headers=auth).json()["error"]["code"] == "model_http"
    due_after = client.get("/api/v1/reviews/due", headers=auth)
    assert due_after.status_code == 200
    assert {q["id"] for q in due_after.json()} == {q["id"] for q in due_before.json()}, \
        "模型故障前后可复习题目集合不变（rating_previews 时间戳每次都变，不能逐字节比）"
    assert client.get("/health").status_code == 200


def test_api_and_worker_end_to_end_survives_api_restart(client, auth, admin):
    """B2 验收：API 入队 → worker 处理 → API/SSE 读到回复；换一个 app 实例（模拟重启）历史与事件仍在。"""
    from fastapi.testclient import TestClient

    from mtt.main import create_app

    engine = mtt.db.engine
    admin_id, _ = admin
    session_id = client.post("/api/v1/agent/sessions", headers=auth, json={"mode": "chat"}).json()["id"]
    posted = client.post(f"/api/v1/agent/sessions/{session_id}/messages", headers=auth,
                         json={"client_message_id": "e2e-1", "content": "你好"}).json()
    run_id = posted["run"]["id"]
    assert posted["run"]["status"] == "queued"

    gateway = FakeGateway(reply="你好！我是管理端助手。")
    worker = make_worker(engine, gateway)
    while worker.run_once() not in (run_id, None):
        pass

    run = client.get(f"/api/v1/agent/runs/{run_id}", headers=auth).json()
    assert run["status"] == "succeeded" and run["intent"] == "general_qa" and run["model"] == "fake"
    messages = client.get(f"/api/v1/agent/sessions/{session_id}/messages", headers=auth).json()
    assert [(m["role"], m["content"]) for m in messages] == [
        ("user", "你好"), ("assistant", "你好！我是管理端助手。")]

    restarted = TestClient(create_app())
    with restarted:
        assert restarted.get(f"/api/v1/agent/runs/{run_id}", headers=auth).json()["status"] == "succeeded"
        body = "".join(part for part in _stream(restarted, auth, run_id))
    assert body.count("event: run.status") == 2 and "event: message.completed" in body and "event: close" in body
    # 同一条 client_message_id 重放：仍指向同一个 run，不会再次入队
    replay = client.post(f"/api/v1/agent/sessions/{session_id}/messages", headers=auth,
                         json={"client_message_id": "e2e-1", "content": "你好"})
    assert replay.status_code == 200 and replay.json()["run"]["id"] == run_id
    assert client.get(f"/api/v1/agent/runs?session_id={session_id}", headers=auth).json().__len__() == 1


def _stream(client, auth, run_id):
    with client.stream("GET", f"/api/v1/agent/runs/{run_id}/events?poll_seconds=0.05",
                       headers=auth) as response:
        yield from response.iter_text()
