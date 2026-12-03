"""llm.gateway：OpenAI 兼容模型网关的结构化输出、工具调用、用量与错误脱敏。

全部通过 httpx.MockTransport 断言请求体与响应解析，不访问网络。
"""

import json
import time

import httpx
import pytest
from pydantic import BaseModel, Field

from mtt.config import settings
from mtt.llm import gateway
from mtt.llm.gateway import (
    ModelHTTPError,
    ModelNotConfiguredError,
    ModelOutputError,
    OpenAICompatibleGateway,
    ToolCall,
    Usage,
    get_gateway,
)

KEY = "sk-local-test-secret"


class Intent(BaseModel):
    intent: str = Field(pattern="^(chitchat|bank_manage)$")
    confidence: float = Field(ge=0, le=1)


def make_gateway(handler, **overrides) -> OpenAICompatibleGateway:
    options = {"api_key": KEY, "base_url": "https://model.test/v1", "model": "test-model",
               "transport": httpx.MockTransport(handler), **overrides}
    return OpenAICompatibleGateway(**options)


def reply(content: str = "", *, tool_calls=None, usage=None, finish="stop", model="test-model"):
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return httpx.Response(200, json={"id": "c1", "model": model, "choices": [
        {"index": 0, "message": message, "finish_reason": finish}],
        "usage": usage or {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}})


def test_complete_returns_text_usage_and_actual_model():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["Authorization"]
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return reply("你好", model="test-model-2026")

    completion = make_gateway(handler).complete(
        [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}], temperature=0.3)

    assert seen["auth"] == f"Bearer {KEY}" and seen["url"] == "https://model.test/v1/chat/completions"
    assert seen["body"]["model"] == "test-model" and seen["body"]["temperature"] == 0.3
    assert len(seen["body"]["messages"]) == 2 and "tools" not in seen["body"]
    assert completion.text == "你好" and completion.tool_calls == []
    assert completion.usage == Usage(11, 7) and completion.model == "test-model-2026"
    assert completion.finish_reason == "stop"


def test_complete_passes_tools_and_parses_tool_calls():
    tools = [{"type": "function", "function": {"name": "banks_list", "description": "d",
                                               "parameters": {"type": "object", "properties": {}}}}]
    calls = [{"id": "call_1", "type": "function",
              "function": {"name": "banks_list", "arguments": '{"limit": 5}'}},
             {"id": "call_2", "type": "function",
              "function": {"name": "questions_search", "arguments": '{"q": "表达式"}'}}]

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["tools"] == tools and body["tool_choice"] == "auto"
        return reply(tool_calls=calls, finish="tool_calls")

    completion = make_gateway(handler).complete([{"role": "user", "content": "列出题库"}],
                                                tools=tools, tool_choice="auto")
    assert completion.tool_calls == [
        ToolCall("call_1", "banks_list", {"limit": 5}),
        ToolCall("call_2", "questions_search", {"q": "表达式"}),
    ]
    assert completion.finish_reason == "tool_calls" and completion.text == ""


def test_complete_rejects_malformed_tool_arguments():
    calls = [{"id": "call_x", "type": "function",
              "function": {"name": "banks_list", "arguments": '{"limit": 5'}}]
    with pytest.raises(ModelOutputError) as broken:
        make_gateway(lambda r: reply(tool_calls=calls)).complete([], tools=[{"type": "function"}])
    assert "banks_list" in broken.value.message


def test_structured_validates_against_schema_and_strips_code_fences():
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["response_format"] == {"type": "json_object"}
        assert '"intent"' in body["messages"][0]["content"], "schema 需随提示词下发"
        return reply('```json\n{"intent": "bank_manage", "confidence": 0.9}\n```')

    result = make_gateway(handler).structured([{"role": "user", "content": "我的题库有几题"}], Intent)
    assert result == Intent(intent="bank_manage", confidence=0.9)


def test_structured_reports_validation_errors_with_field_paths():
    with pytest.raises(ModelOutputError) as invalid:
        make_gateway(lambda r: reply('{"intent": "teleport", "confidence": 3}')).structured([], Intent)
    assert "intent" in invalid.value.message and "confidence" in invalid.value.message
    assert "teleport" in invalid.value.message, "错误里要带回模型原值，便于排查"


def test_structured_rejects_non_json_output():
    with pytest.raises(ModelOutputError):
        make_gateway(lambda r: reply("抱歉，我无法完成")).structured([], Intent)


def test_structured_json_schema_mode_sends_strict_schema():
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["response_format"]["type"] == "json_schema"
        assert body["response_format"]["json_schema"]["schema"] == Intent.model_json_schema()
        assert body["response_format"]["json_schema"]["name"] == "Intent"
        return reply('{"intent": "chitchat", "confidence": 0.5}')

    result = make_gateway(handler, structured_mode="json_schema").structured([], Intent)
    assert result.intent == "chitchat"


def test_http_errors_are_sanitized_and_never_contain_the_key():
    with pytest.raises(ModelHTTPError) as unauthorized:
        make_gateway(lambda r: httpx.Response(401, json={"error": {"message": "bad key"}})).complete([])
    assert "401" in unauthorized.value.message and KEY not in unauthorized.value.message

    with pytest.raises(ModelHTTPError) as broken:
        make_gateway(lambda r: httpx.Response(500, text="upstream exploded")).complete([])
    assert "500" in broken.value.message and "upstream exploded" in broken.value.message

    def offline(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(ModelHTTPError) as unreachable:
        make_gateway(offline).complete([])
    assert KEY not in unreachable.value.message


def test_not_configured_points_at_env_var_without_calling_out():
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("未配置 Key 时不应发起请求")

    with pytest.raises(ModelNotConfiguredError) as missing:
        make_gateway(handler, api_key="").complete([])
    assert "MTT_MODEL_API_KEY" in missing.value.message


def test_ping_reports_connectivity_without_raising_or_leaking():
    start = time.monotonic()
    ok = make_gateway(lambda r: reply("pong", usage={"prompt_tokens": 1, "completion_tokens": 1,
                                                      "total_tokens": 2})).ping()
    assert ok["ok"] is True and ok["model"] == "test-model" and ok["latency_ms"] >= 0
    assert time.monotonic() - start < 5 and KEY not in json.dumps(ok)

    failed = make_gateway(lambda r: httpx.Response(503, text="overloaded")).ping()
    assert failed == {"ok": False, "error": failed["error"]} and "503" in failed["error"]

    unconfigured = make_gateway(lambda r: reply(), api_key="").ping()
    assert unconfigured["ok"] is False and "MTT_MODEL_API_KEY" in unconfigured["error"]


def test_usage_merges_and_serializes_for_run_records():
    total = Usage(11, 7).merge(Usage(4, 2))
    assert total.input_tokens == 15 and total.output_tokens == 9 and total.total_tokens == 24
    assert total.as_dict() == {"input_tokens": 15, "output_tokens": 9, "total_tokens": 24}


def test_get_gateway_reads_settings_at_call_time(monkeypatch):
    monkeypatch.setattr(settings, "model_api_key", "k2")
    monkeypatch.setattr(settings, "model_base_url", "https://api.example.test/v1/")
    monkeypatch.setattr(settings, "model_name", "mini-x")
    live = get_gateway()
    assert live.model == "mini-x" and live.base_url == "https://api.example.test/v1"
    assert live.structured_mode == settings.model_structured_mode

    monkeypatch.setattr(settings, "model_base_url", "")
    monkeypatch.setattr(settings, "model_name", "")
    defaults = get_gateway()
    assert defaults.base_url == "https://api.openai.com/v1" and defaults.model == "gpt-4o-mini"


def test_explain_call_llm_goes_through_gateway_with_existing_behavior(monkeypatch):
    from mtt.explain import service

    class Fake:
        def complete(self, messages, **kwargs):
            self.messages, self.kwargs = messages, kwargs
            return gateway.Completion(text="讲题回复", tool_calls=[], usage=Usage(1, 1), model="m",
                                      finish_reason="stop")

    fake = Fake()
    monkeypatch.setattr(service, "get_gateway", lambda: fake)
    assert service.call_llm([{"role": "user", "content": "q"}]) == "讲题回复"
    assert fake.messages == [{"role": "user", "content": "q"}] and fake.kwargs == {"temperature": 0.3}
