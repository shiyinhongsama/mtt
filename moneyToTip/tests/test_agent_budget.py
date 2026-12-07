"""运行预算与模型死循环防护：默认对齐设计"8 个模型/工具循环"，重复调用提前中止。"""

import json
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlmodel import Session, create_engine

import mtt.db
from mtt.agent_runtime import service
from mtt.agent_runtime.models import AgentRun
from mtt.agent_runtime.worker import AgentWorker
from mtt.config import settings
from mtt.identity.service import create_user
from tests.test_agent_worker_tools import ScriptedGateway, call


@pytest.fixture
def db(tmp_path: Path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'budget.db'}")
    monkeypatch.setattr(mtt.db, "engine", engine)
    mtt.db.run_migrations()
    with Session(engine) as session:
        alice, _ = create_user(session, "alice", password="local-test-password")
        alice_id = alice.id
    return engine, alice_id


def run_worker(engine, gateway):
    return AgentWorker(gateway=gateway, engine=engine, worker_id="w1", checkpointer=InMemorySaver())


def enqueue(engine, owner_id, content="任务") -> int:
    with Session(engine) as session:
        session_id = service.create_session(session, owner_id, mode="manage").id
        return service.post_message(session, owner_id, session_id, client_message_id=content,
                                    parts=[{"type": "text", "text": content}])[1].id


def load(engine, run_id) -> AgentRun:
    with Session(engine) as session:
        return session.get(AgentRun, run_id)


def test_run_budget_defaults_to_24_and_is_configurable(db, monkeypatch):
    engine, alice = db
    run_id = enqueue(engine, alice)
    assert load(engine, run_id).max_steps == 24, "默认 24 步 ≈ 设计文档的 8 个模型/工具循环"

    monkeypatch.setattr(settings, "agent_max_steps", 40)
    run_id = enqueue(engine, alice, content="另一个任务")
    assert load(engine, run_id).max_steps == 40


def test_many_distinct_tool_calls_fit_default_budget(db):
    """第三轮真实对话的常态：模型连续用多个不同工具，不应再被 8 步卡死。"""
    engine, alice = db
    gateway = ScriptedGateway(
        [call("banks_list")],
        [call("questions_search", q="表达式")],
        [call("questions_search", q="网络")],
        [call("categories_tree")],
        [call("questions_search", q="Python", limit=5)],
        "整理完了。",
    )
    run_id = enqueue(engine, alice)
    run_worker(engine, gateway).run_once()
    run = load(engine, run_id)
    assert run.status == "succeeded", run.error
    assert run.step_count == 11, "5 个工具 + 6 次模型调用"
    assert len(json.loads(run.result)["side_effects"]) == 5


def test_repeated_identical_tool_call_stops_early(db):
    """模型连续 3 次用相同参数调同一工具：直接中止并给出明确错误，而不是耗光预算。"""
    engine, alice = db
    gateway = ScriptedGateway(*[[call("banks_list")] for _ in range(10)])
    run_id = enqueue(engine, alice)
    run_worker(engine, gateway).run_once()
    run = load(engine, run_id)
    assert run.status == "failed"
    assert json.loads(run.error)["code"] == "repeated_tool_loop"
    assert run.step_count < 8, "第三次重复就中止，不继续消耗预算"
    assert json.loads(run.result)["side_effects"], "前两次成功调用仍如实记录"


def test_budget_error_message_is_actionable(db):
    engine, alice = db
    # 用不同参数避免触发重复检测，凑满预算
    gateway = ScriptedGateway(*[[call("questions_search", q=f"q{i}")] for i in range(40)])
    run_id = enqueue(engine, alice)
    run_worker(engine, gateway).run_once()
    run = load(engine, run_id)
    assert run.status == "failed"
    error = json.loads(run.error)
    assert error["code"] == "step_budget_exceeded"
    assert "MTT_AGENT_MAX_STEPS" in error["message"]
    assert "拆" in error["message"]
