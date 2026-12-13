"""B3 支撑端点：Run 详情时间线（run+steps+events）、模型配置只读状态、模型连接测试。

模型状态永不返回 Key；连接测试覆盖 ping、结构化输出与工具调用三种能力。
"""

import json

import pytest
from sqlmodel import Session

from mtt.agent_runtime import events, runs, service, steps
from mtt.config import settings
from mtt.db import engine
from mtt.llm.gateway import Completion, ModelOutputError, ToolCall, Usage

BASE = "/api/v1/agent"


def make_finished_run(admin) -> int:
    owner_id, _ = admin
    with Session(engine) as session:
        session_id = service.create_session(session, owner_id).id
        run = service.post_message(session, owner_id, session_id, client_message_id=f"timeline-{session_id}",
                                   parts=[{"type": "text", "text": "你好"}])[1]
        runs.transition(session, run, "running")
        steps.record_step(session, run, type="model", tool="fake-model", status="succeeded", duration_ms=42)
        steps.record_step(session, run, type="tool", tool="banks_list", status="succeeded", duration_ms=3,
                          args_summary={"verbose": True})
        events.record_event(session, run.id, "run.status", {"status": "running"})
        events.record_event(session, run.id, "message.completed", {"message_id": 1, "text": "你好"})
        runs.transition(session, run, "succeeded", usage={"input_tokens": 12, "output_tokens": 5, "total_tokens": 17})
        session.commit()
        return run.id


def test_timeline_returns_run_steps_and_events_in_order(client, auth, admin):
    run_id = make_finished_run(admin)
    response = client.get(f"{BASE}/runs/{run_id}/timeline", headers=auth)
    assert response.status_code == 200
    body = response.json()
    assert body["run"]["id"] == run_id and body["run"]["status"] == "succeeded"
    assert body["run"]["usage"]["total_tokens"] == 17
    assert [s["tool"] for s in body["steps"]] == ["fake-model", "banks_list"]
    assert [s["seq"] for s in body["steps"]] == [1, 2]
    assert body["steps"][0]["duration_ms"] == 42
    assert body["steps"][1]["args_summary"] == {"verbose": True}
    assert [e["type"] for e in body["events"]] == ["run.status", "message.completed"]
    assert all("id" in e and "created_at" in e for e in body["events"])
    assert client.get(f"{BASE}/runs/999999/timeline", headers=auth).status_code == 404


def test_model_status_never_exposes_key(client, auth, monkeypatch):
    monkeypatch.setattr(settings, "model_api_key", "sk-must-not-leak")
    monkeypatch.setattr(settings, "model_base_url", "https://api.example.test/v1")
    monkeypatch.setattr(settings, "model_name", "mini-x")
    monkeypatch.setattr(settings, "model_structured_mode", "json_object")
    body = client.get(f"{BASE}/model/status", headers=auth).json()
    assert body["configured"] is True
    assert body["base_url"] == "https://api.example.test/v1"
    assert body["model"] == "mini-x"
    assert body["structured_mode"] == "json_object"
    assert body["generation_max_count"] == settings.agent_generation_max_count
    assert body["document_max_upload_bytes"] == settings.agent_document_max_upload_bytes
    assert "sk-must-not-leak" not in json.dumps(body)

    monkeypatch.setattr(settings, "model_api_key", "")
    assert client.get(f"{BASE}/model/status", headers=auth).json()["configured"] is False


class CapableGateway:
    def ping(self):
        return {"ok": True, "model": "fake", "latency_ms": 7}

    def structured(self, messages, schema, **kwargs):
        return schema(intent="chitchat", confidence=0.9)

    def complete(self, messages, **kwargs):
        return Completion(text="", tool_calls=[ToolCall("c1", "banks_list", {})],
                          usage=Usage(5, 2), model="fake", finish_reason="tool_calls")


class NoToolsGateway(CapableGateway):
    def complete(self, messages, **kwargs):
        return Completion(text="我不支持工具", tool_calls=[], usage=Usage(5, 2), model="fake",
                          finish_reason="stop")


class BrokenStructuredGateway(CapableGateway):
    def structured(self, messages, schema, **kwargs):
        raise ModelOutputError("模型输出不是合法 JSON：Expecting value")


def test_model_test_reports_each_capability(client, auth, monkeypatch):
    import mtt.agent_runtime.router as router_module
    monkeypatch.setattr(router_module, "get_gateway", lambda: CapableGateway())
    body = client.post(f"{BASE}/model/test", headers=auth).json()
    assert body["ok"] is True
    assert body["ping"]["ok"] is True and body["ping"]["model"] == "fake"
    assert body["structured"] == {"ok": True, "intent": "chitchat", "confidence": 0.9}
    assert body["tools"]["ok"] is True and body["tools"]["tool"] == "banks_list"

    monkeypatch.setattr(router_module, "get_gateway", lambda: NoToolsGateway())
    body = client.post(f"{BASE}/model/test", headers=auth).json()
    assert body["ok"] is False and body["tools"]["ok"] is False
    assert "tool_calls" in body["tools"]["error"]

    monkeypatch.setattr(router_module, "get_gateway", lambda: BrokenStructuredGateway())
    body = client.post(f"{BASE}/model/test", headers=auth).json()
    assert body["ok"] is False and body["structured"]["ok"] is False
    assert "JSON" in body["structured"]["error"]
