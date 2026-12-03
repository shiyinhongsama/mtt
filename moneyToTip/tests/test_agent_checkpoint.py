"""A3 · LangGraph checkpoint 边界：thread_id 映射、strict 序列化、checkpoint 不含 Key、Postgres 连接串。

PostgresSaver 的真实建表与读写需在 MTT_TEST_POSTGRES_URL 下验收；这里覆盖与方言无关的契约。
"""

import json

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from mtt.agent_runtime import checkpoint
from mtt.agent_runtime.checkpoint import (
    build_checkpointer,
    parse_run_id,
    psycopg_conninfo,
    strict_serde,
    thread_id_for,
)
from mtt.agent_runtime.graph import GraphState, build_graph
from mtt.config import Settings

STATE_KEYS = set(GraphState.__annotations__)


class _Gateway:
    api_key = "sk-sentinel-must-never-leak-into-checkpoint"

    def structured(self, messages, schema, **kwargs):
        return schema(intent="bank_manage", confidence=0.9)

    def complete(self, messages, **kwargs):
        from mtt.llm.gateway import Completion, Usage
        return Completion(text="好的，已列出题库。", tool_calls=[], usage=Usage(3, 4), model="fake",
                          finish_reason="stop")


def test_thread_id_is_derived_from_run_id_only():
    assert thread_id_for(42) == "agentrun:42"
    assert parse_run_id("agentrun:42") == 42
    for foreign in ("42", "", None, "session:42", "agentrun:", "agentrun:4x"):
        assert parse_run_id(foreign) is None
    assert checkpoint.parse_run_id(thread_id_for(7)) == 7


def test_strict_serde_round_trips_plain_data_and_refuses_arbitrary_objects():
    serde = strict_serde()
    plain = {"a": 1, "b": "文本", "c": [1, {"d": True}], "e": None, "f": 1.5}
    assert serde.loads_typed(serde.dumps_typed(plain)) == plain

    class Widget:
        pass

    with pytest.raises(TypeError):
        serde.dumps_typed({"w": Widget()})


def test_checkpoint_holds_only_plain_state_and_no_secrets():
    saver = InMemorySaver(serde=strict_serde())
    gateway = _Gateway()
    graph = build_graph(gateway, checkpointer=saver)
    config = {"configurable": {"thread_id": thread_id_for(42)}}
    graph.invoke({"run_id": 42, "mode": "auto", "history": [{"role": "user", "content": "列出题库"}]}, config)

    saved = list(saver.list(config))
    assert saved, "图执行后至少有一个 checkpoint"
    for item in saved:
        channel_values = item.checkpoint["channel_values"]
        # branch:* 与 __start__ 等是 LangGraph 自己的通道；业务只认 GraphState，不依赖这些内部字段
        def internal(key: str) -> bool:
            return key.startswith("branch:") or (key.startswith("__") and key.endswith("__"))

        values = {key: value for key, value in channel_values.items() if not internal(key)}
        assert set(values) <= STATE_KEYS, f"checkpoint 出现未知字段：{set(values) - STATE_KEYS}"
        dumped = json.dumps(values, ensure_ascii=False)
        assert gateway.api_key not in dumped
        assert "api_key" not in dumped and "Authorization" not in dumped
        assert json.loads(dumped) == values, "状态必须能原样 JSON 化，不依赖任何 Python 对象"
    final = saver.get_tuple(config).checkpoint["channel_values"]
    assert final["intent"] == "bank_manage" and final["reply"] == "好的，已列出题库。"


def test_psycopg_conninfo_strips_sqlalchemy_dialect_prefix():
    url = "postgresql+psycopg://mt:local-only@db:5432/moneytotip?sslmode=disable"
    assert psycopg_conninfo(url) == "postgresql://mt:local-only@db:5432/moneytotip?sslmode=disable"
    assert psycopg_conninfo("sqlite:///x.db") == "sqlite:///x.db"


def test_build_checkpointer_skips_sqlite_and_requires_postgres():
    assert build_checkpointer(Settings(database_url="sqlite:///local.db")) is None
    with pytest.raises(ValueError):
        build_checkpointer(Settings(database_url="mysql://not-supported"))
