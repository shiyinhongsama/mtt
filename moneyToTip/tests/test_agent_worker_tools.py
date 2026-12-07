"""agent_runtime.worker + graph 工具循环：R0/R1 直接执行，R2 等审批，批准/拒绝/过期后恢复。

FakeGateway.script 按顺序给出每次 complete() 的结果：list[ToolCall] → 工具调用；str → 最终文本。
"""

import json
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlmodel import Session, create_engine, select

import mtt.db
from mtt.agent_runtime import approvals, events, runs, service
from mtt.agent_runtime.models import AgentApproval, AgentRun, AgentStep
from mtt.agent_runtime.worker import AgentWorker
from mtt.corpus.models import Question
from mtt.corpus.maintenance import add_question, create_bank
from mtt.corpus.schemas import QuestionCreate
from mtt.identity.service import create_user
from mtt.llm.gateway import Completion, ToolCall, Usage
from mtt.timeutil import utcnow


class ScriptedGateway:
    def __init__(self, *script):
        self.script = list(script)
        self.complete_calls: list[list[dict]] = []
        self.on_tool_round: list = []

    def structured(self, messages, schema, **kwargs):
        return schema(intent="bank_manage", confidence=0.9)

    def complete(self, messages, **kwargs):
        self.complete_calls.append({"messages": messages, "tools": kwargs.get("tools")})
        for hook in self.on_tool_round:
            hook()
        if self.script:
            step = self.script.pop(0)
            if isinstance(step, list):
                return Completion(text="", tool_calls=step, usage=Usage(10, 2), model="fake", finish_reason="tool_calls")
            return Completion(text=step, tool_calls=[], usage=Usage(10, 5), model="fake", finish_reason="stop")
        return Completion(text="（脚本耗尽）", tool_calls=[], usage=Usage(1, 1), model="fake", finish_reason="stop")

    def ping(self):
        return {"ok": True, "model": "fake", "latency_ms": 1}


def call(name, **arguments) -> ToolCall:
    return ToolCall(id=f"call-{name}-{len(arguments)}", name=name, arguments=arguments)


@pytest.fixture
def db(tmp_path: Path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'tools-worker.db'}")
    monkeypatch.setattr(mtt.db, "engine", engine)
    mtt.db.run_migrations()
    with Session(engine) as session:
        alice, _ = create_user(session, "alice", password="local-test-password")
        alice_id = alice.id
    return engine, alice_id


def make_worker(engine, gateway, **kwargs) -> AgentWorker:
    return AgentWorker(gateway=gateway, engine=engine, worker_id=kwargs.pop("worker_id", "w1"),
                       checkpointer=kwargs.pop("checkpointer", InMemorySaver()), **kwargs)


def enqueue(engine, owner_id, content="帮我整理题库", mode="manage") -> tuple[int, int]:
    with Session(engine) as session:
        session_id = service.create_session(session, owner_id, mode=mode).id
        run = service.post_message(session, owner_id, session_id, client_message_id=str(id(content)),
                                   parts=[{"type": "text", "text": content}])[1]
        return session_id, run.id


def load(engine, model, key):
    with Session(engine) as session:
        return session.get(model, key)


def steps_of(engine, run_id) -> list[AgentStep]:
    with Session(engine) as session:
        return list(session.exec(select(AgentStep).where(AgentStep.run_id == run_id)
                                 .order_by(AgentStep.seq)).all())


def event_types(engine, run_id) -> list[str]:
    with Session(engine) as session:
        return [e.type for e in session.exec(select(events.AgentEvent).where(
            events.AgentEvent.run_id == run_id).order_by(events.AgentEvent.id)).all()]


def seed_question(engine, owner_id) -> tuple[int, dict]:
    with Session(engine) as session:
        bank_id = create_bank(session, owner_id, "Python 基础")["id"]
        question = add_question(session, owner_id, QuestionCreate(
            stem="表达式 2 ** 3 的结果是什么？", answer="8", options=["6", "8"], source="教程", bank_id=bank_id))
    return bank_id, question


def test_r0_r1_tools_run_in_loop_and_side_effects_are_recorded(db):
    engine, alice = db
    gateway = ScriptedGateway(
        [call("banks_list"), call("questions_create", stem="len('abc') 等于多少？", answer="3", qtype="blank",
                                  source="教程", tags=["Python"])],
        "已列出题库并创建了一道待确认的题。",
    )
    session_id, run_id = enqueue(engine, alice)
    make_worker(engine, gateway).run_once()

    run = load(engine, AgentRun, run_id)
    assert run.status == "succeeded" and run.step_count == 4, "model + 2 tools + model"
    assert json.loads(run.result)["side_effects"] == [
        {"tool": "banks_list", "risk": "R0", "ok": True}, {"tool": "questions_create", "risk": "R1", "ok": True}]
    with Session(engine) as session:
        messages = service.list_messages(session, alice, session_id)
        created = session.exec(select(Question).where(Question.stem == "len('abc') 等于多少？")).one()
    assert messages[-1].role == "assistant" and json.loads(messages[-1].parts)[0]["text"].startswith("已列出题库")
    assert created.status == "pending" and created.owner_id == alice
    assert [s.type for s in steps_of(engine, run_id)] == ["model", "tool", "tool", "model"]
    assert [s.tool for s in steps_of(engine, run_id)][1:3] == ["banks_list", "questions_create"]
    assert event_types(engine, run_id) == ["run.status", "tool.completed", "tool.completed", "message.completed",
                                           "run.status"]
    # 模型第二次调用看到了工具结果
    second_call = gateway.complete_calls[1]["messages"]
    assert [m["role"] for m in second_call] == ["system", "user", "assistant", "tool", "tool"]
    assert second_call[0]["role"] == "system" and gateway.complete_calls[0]["tools"], "第一轮必须带 tools 定义"


def test_r2_tool_pauses_for_approval_then_applies_and_resumes(db):
    engine, alice = db
    bank_id, question = seed_question(engine, alice)
    gateway = ScriptedGateway([call("questions_set_status", question_ids=[question["id"]], status="active")],
                              "已确认 1 道题进入复习。")
    _, run_id = enqueue(engine, alice, content="把这道题设为复习中")
    worker = make_worker(engine, gateway)

    worker.run_once()
    run = load(engine, AgentRun, run_id)
    assert run.status == "waiting_approval", "R2 只生成卡片，不写入"
    assert load(engine, Question, question["id"]).status == "pending"
    approval = load(engine, AgentApproval, 1)
    assert approval.status == "pending" and approval.run_id == run_id
    assert "approval.required" in event_types(engine, run_id)
    assert gateway.script == ["已确认 1 道题进入复习。"], "模型还没来得及看到审批结果"

    with Session(engine) as session:
        decided, requeued = approvals.decide(session, alice, approval.id, "approve")
    assert requeued.status == "queued"

    worker.run_once()
    run = load(engine, AgentRun, run_id)
    assert run.status == "succeeded" and load(engine, Question, question["id"]).status == "active"
    assert load(engine, AgentApproval, approval.id).status == "applied"
    assert json.loads(run.result)["side_effects"][0]["tool"] == "questions_set_status"
    assert json.loads(run.result)["side_effects"][0]["applied"]["confirmed"] == [question["id"]]
    assert "approval.applied" in event_types(engine, run_id)
    resume_call = gateway.complete_calls[-1]["messages"]
    assert [m["role"] for m in resume_call][-2:] == ["assistant", "tool"], "恢复时模型看到原 tool_call 与结果"
    assert json.loads(resume_call[-1]["content"])["ok"] is True
    with Session(engine) as session:
        replies = [m for m in service.list_messages(session, alice, run.session_id) if m.role == "assistant"]
    assert len(replies) == 1 and "已确认" in json.loads(replies[0].parts)[0]["text"]


def test_rejected_approval_resumes_without_writing(db):
    engine, alice = db
    bank_id, question = seed_question(engine, alice)
    gateway = ScriptedGateway([call("questions_set_status", question_ids=[question["id"]], status="active")],
                              "好的，已取消这次确认。")
    _, run_id = enqueue(engine, alice)
    worker = make_worker(engine, gateway)
    worker.run_once()
    with Session(engine) as session:
        _, _ = approvals.decide(session, alice, 1, "reject")
    worker.run_once()

    run = load(engine, AgentRun, run_id)
    assert run.status == "succeeded" and load(engine, Question, question["id"]).status == "pending"
    assert load(engine, AgentApproval, 1).status == "rejected"
    tool_result = json.loads(gateway.complete_calls[-1]["messages"][-1]["content"])
    assert tool_result["ok"] is False and tool_result["error"]["code"] == "approval_rejected"
    assert json.loads(run.result)["side_effects"] == [
        {"tool": "questions_set_status", "risk": "R2", "ok": False, "rejected": True}], \
        "被拒绝的操作也留审计记录，但不产生任何写入"


def test_stale_approval_expires_on_apply_and_nothing_is_written(db):
    engine, alice = db
    bank_id, question = seed_question(engine, alice)
    gateway = ScriptedGateway([call("questions_set_status", question_ids=[question["id"]], status="active")],
                              "题目在审批期间被改过，请重新预览。")
    _, run_id = enqueue(engine, alice)
    worker = make_worker(engine, gateway)
    worker.run_once()
    with Session(engine) as session:
        # 批准前资源没变 → approved；但 worker 应用前题目被别处改了 → apply 时判定过期
        _, _ = approvals.decide(session, alice, 1, "approve")
        from mtt.corpus.maintenance import edit_question
        from mtt.corpus.schemas import QuestionUpdate
        edit_question(session, alice, question["id"], QuestionUpdate(difficulty=5))
    worker.run_once()

    run = load(engine, AgentRun, run_id)
    assert run.status == "succeeded"
    assert load(engine, AgentApproval, 1).status == "expired"
    assert load(engine, Question, question["id"]).status == "pending"
    assert json.loads(gateway.complete_calls[-1]["messages"][-1]["content"])["error"]["code"] == "approval_expired"


def test_step_budget_stops_run_with_visible_error(db):
    engine, alice = db
    # 不同参数避免触发重复检测；小预算让测试快速到位
    gateway = ScriptedGateway(*[[call("questions_search", q=f"q{i}")] for i in range(20)])
    _, run_id = enqueue(engine, alice)
    with Session(engine) as session:
        run = session.get(AgentRun, run_id)
        run.max_steps = 8
        session.add(run)
        session.commit()
    make_worker(engine, gateway).run_once()

    run = load(engine, AgentRun, run_id)
    assert run.status == "failed" and json.loads(run.error)["code"] == "step_budget_exceeded"
    assert run.step_count <= run.max_steps
    assert json.loads(run.result)["side_effects"], "已执行的只读工具仍记入结果"


def test_cancel_during_tool_loop_stops_before_remaining_tools(db):
    engine, alice = db
    session_id, run_id = enqueue(engine, alice)
    gateway = ScriptedGateway([call("banks_list"), call("questions_create", stem="x", answer="y", source="s")], "done")
    def cancel_now():
        if gateway.complete_calls:
            with Session(engine) as session:
                runs.request_cancel(session, alice, run_id)
    gateway.on_tool_round.append(cancel_now)
    # cancel hook fires on every complete(); the first is the planning call, so cancel is requested before tools run
    make_worker(engine, gateway).run_once()
    run = load(engine, AgentRun, run_id)
    assert run.status == "cancelled" and json.loads(run.result)["side_effects"] == []
    with Session(engine) as session:
        assert [m.role for m in service.list_messages(session, alice, session_id)] == ["user"]


def test_crash_after_card_creation_requeues_to_waiting_without_duplicate_card(db):
    engine, alice = db
    bank_id, question = seed_question(engine, alice)
    from mtt.agent_runtime import policy
    from mtt.agent_runtime.tools import build_args
    with Session(engine) as session:
        session_id = service.create_session(session, alice).id
        run = service.post_message(session, alice, session_id, client_message_id="c", parts=[])[1]
        runs.claim_next(session, "dead")
        policy.execute_tool(session, owner_id=alice, run_id=run.id, name="questions_set_status",
                            args=build_args("questions_set_status", {"question_ids": [question["id"]], "status": "active"}))
        run_id = run.id
    with Session(engine) as session:
        stale = session.get(AgentRun, run_id)
        stale.lease_expires_at = utcnow()
        session.add(stale)
        session.commit()
        runs.reclaim_expired_leases(session, now=utcnow())

    gateway = ScriptedGateway("should not be called")
    make_worker(engine, gateway).run_once()
    run = load(engine, AgentRun, run_id)
    assert run.status == "waiting_approval" and gateway.complete_calls == []
    with Session(engine) as session:
        assert len(session.exec(select(AgentApproval).where(AgentApproval.run_id == run_id)).all()) == 1


def test_export_tool_attaches_artifact_to_reply(db):
    engine, alice = db
    bank_id, _ = seed_question(engine, alice)
    gateway = ScriptedGateway([call("banks_export", bank_id=bank_id, format="json")], "已导出 JSON。")
    session_id, run_id = enqueue(engine, alice, content="导出题库")
    make_worker(engine, gateway).run_once()
    run = load(engine, AgentRun, run_id)
    assert run.status == "succeeded"
    with Session(engine) as session:
        reply = service.list_messages(session, alice, session_id)[-1]
    parts = json.loads(reply.parts)
    assert parts[0]["type"] == "text" and parts[1]["type"] == "artifact"
    assert parts[1]["artifact_id"] == json.loads(run.result)["artifacts"][0]["artifact_id"]
    assert parts[1]["download_url"].startswith("/api/v1/agent/artifacts/")
