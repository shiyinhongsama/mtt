"""模型网关：OpenAI 兼容 chat completions 的统一入口，供讲题、意图路由与 Agent 工具循环共用。

- complete：返回文本或 tool_calls；网关不执行任何工具，只把模型响应转成强类型结果
- structured：按 Pydantic 模型返回已校验的实例，支持 json_object（默认）、json_schema、prompt 三种模式
- Usage：token 用量，供 AgentRun.usage 记录
- 错误：ModelNotConfiguredError / ModelOutputError / ModelHTTPError；message 永远不含 API Key 与请求头
"""

import json
import re
import time
from dataclasses import dataclass
from typing import Protocol

import httpx
from pydantic import BaseModel, ValidationError

from mtt.config import Settings, settings

STRUCTURED_MODES = ("json_object", "json_schema", "prompt")
DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o-mini"


class ModelError(Exception):
    """模型调用失败基类；code 稳定供 API 映射，message 不含 API Key、请求头或完整提示词。"""

    code = "model_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ModelNotConfiguredError(ModelError):
    """缺少 MTT_MODEL_API_KEY；在发起任何网络请求前抛出。"""

    code = "model_not_configured"


class ModelOutputError(ModelError):
    """模型输出不满足约定：非 JSON、工具参数不合法、不符合 schema。"""

    code = "model_output"


class ModelHTTPError(ModelError):
    """上游 HTTP 错误或网络不可达。"""

    code = "model_http"


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def merge(self, other: "Usage") -> "Usage":
        return Usage(self.input_tokens + other.input_tokens, self.output_tokens + other.output_tokens)

    def as_dict(self) -> dict:
        return {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens,
                "total_tokens": self.total_tokens}


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass(frozen=True)
class Completion:
    text: str
    tool_calls: list[ToolCall]
    usage: Usage
    model: str
    finish_reason: str


class ModelGateway(Protocol):
    def complete(self, messages: list[dict], *, tools: list[dict] | None = None,
                 tool_choice: str | dict | None = None, temperature: float | None = None,
                 max_tokens: int | None = None, timeout: float | None = None) -> Completion: ...

    def structured(self, messages: list[dict], schema: type[BaseModel],
                   *, temperature: float | None = None) -> BaseModel: ...

    def ping(self) -> dict: ...


def _tool_call(call: dict) -> ToolCall:
    function = call.get("function") or {}
    name = function.get("name") or ""
    if not name:
        raise ModelOutputError("工具调用缺少 name")
    raw = function.get("arguments")
    try:
        arguments = json.loads(raw) if isinstance(raw, str) else (raw or {})
    except json.JSONDecodeError as exc:
        raise ModelOutputError(f"工具 {name} 的 arguments 不是合法 JSON：{exc.msg}") from exc
    if not isinstance(arguments, dict):
        raise ModelOutputError(f"工具 {name} 的 arguments 必须是 JSON 对象")
    return ToolCall(id=call.get("id") or "", name=name, arguments=arguments)


def _parse_completion(data: dict, fallback_model: str) -> Completion:
    choice = (data.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    usage = data.get("usage") or {}
    return Completion(
        text=message.get("content") or "",
        tool_calls=[_tool_call(call) for call in message.get("tool_calls") or []],
        usage=Usage(int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)),
        model=data.get("model") or fallback_model,
        finish_reason=choice.get("finish_reason") or "",
    )


def _extract_json(text: str) -> object:
    stripped = text.strip()
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", stripped)
    if fenced:
        stripped = fenced.group(1).strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise ModelOutputError(f"模型输出不是合法 JSON：{exc.msg}") from exc


def _schema_instruction(schema: type[BaseModel]) -> str:
    return ("只输出一个符合以下 JSON Schema 的 JSON 对象，不要输出其他内容或代码块：\n"
            + json.dumps(schema.model_json_schema(), ensure_ascii=False))


def _validate_structured(text: str, schema: type[BaseModel]) -> BaseModel:
    data = _extract_json(text)
    try:
        return schema.model_validate(data)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(map(str, item['loc']))}: {item['msg']}（收到 {item.get('input')!r}）"
            for item in exc.errors())
        raise ModelOutputError(f"模型输出不符合 {schema.__name__}：{details}") from exc


class OpenAICompatibleGateway:
    """任何 OpenAI 兼容端点（MiniMax、OpenAI、本地推理服务等）；transport 可注入便于测试。"""

    def __init__(self, *, api_key: str, base_url: str, model: str,
                 structured_mode: str = "json_object", timeout: float = 60.0,
                 transport: httpx.BaseTransport | None = None) -> None:
        if structured_mode not in STRUCTURED_MODES:
            raise ValueError(f"structured_mode 必须是：{', '.join(STRUCTURED_MODES)}")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.structured_mode = structured_mode
        self.timeout = timeout
        self._client = httpx.Client(base_url=self.base_url, timeout=timeout, transport=transport)

    def _post(self, payload: dict, timeout: float | None = None) -> dict:
        if not self.api_key:
            raise ModelNotConfiguredError("模型未配置：请设置 MTT_MODEL_API_KEY（管理端全局 BYOK 配置）")
        try:
            response = self._client.post("/chat/completions", json=payload,
                                         headers={"Authorization": f"Bearer {self.api_key}"},
                                         timeout=timeout or self.timeout)
        except httpx.HTTPError as exc:
            raise ModelHTTPError(f"模型服务不可达：{type(exc).__name__}") from exc
        if response.status_code >= 400:
            raise ModelHTTPError(f"模型服务返回 {response.status_code}：{response.text.strip()[:200]}")
        return response.json()

    def complete(self, messages: list[dict], *, tools: list[dict] | None = None,
                 tool_choice: str | dict | None = None, temperature: float | None = None,
                 max_tokens: int | None = None, timeout: float | None = None) -> Completion:
        payload: dict = {"model": self.model, "messages": messages}
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if tools:
            payload["tools"] = tools
            if tool_choice is not None:
                payload["tool_choice"] = tool_choice
        return _parse_completion(self._post(payload, timeout), self.model)

    def structured(self, messages: list[dict], schema: type[BaseModel],
                   *, temperature: float | None = None) -> BaseModel:
        prompted = [{"role": "system", "content": _schema_instruction(schema)}, *messages]
        if self.structured_mode == "prompt":
            completion = self.complete(prompted, temperature=temperature)
        else:
            payload: dict = {"model": self.model, "messages": prompted}
            if temperature is not None:
                payload["temperature"] = temperature
            if self.structured_mode == "json_schema":
                payload["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": schema.__name__, "strict": True,
                                    "schema": schema.model_json_schema()},
                }
            else:
                payload["response_format"] = {"type": "json_object"}
            completion = _parse_completion(self._post(payload), self.model)
        return _validate_structured(completion.text, schema)

    def ping(self) -> dict:
        """连通性测试：永不抛错、永不含 Key，供管理端模型设置页展示。"""
        start = time.monotonic()
        try:
            completion = self.complete([{"role": "user", "content": "ping"}], max_tokens=5, timeout=10.0)
        except ModelError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "model": completion.model,
                "latency_ms": int((time.monotonic() - start) * 1000)}


def get_gateway(config: Settings = settings) -> OpenAICompatibleGateway:
    """按当前配置新建网关；每次读取 settings，便于运行时切换 Key 与模型。"""
    return OpenAICompatibleGateway(
        api_key=config.model_api_key,
        base_url=config.model_base_url or DEFAULT_BASE_URL,
        model=config.model_name or DEFAULT_MODEL,
        structured_mode=config.model_structured_mode,
    )
