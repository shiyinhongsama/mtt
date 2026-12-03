"""LangGraph checkpointer 边界（A3）：thread_id 与 agentrun 的映射、连接与序列化策略。

- thread_id 只由服务端从 run.id 派生，客户端永远不能用它做授权；归属一律走应用表 owner。
- Postgres 用 PostgresSaver + strict msgpack；SQLite（本地/测试）不持久化 checkpoint。
"""

import re

THREAD_PREFIX = "agentrun:"
_THREAD_RE = re.compile(r"^agentrun:(\d+)$")


def thread_id_for(run_id: int) -> str:
    return f"{THREAD_PREFIX}{run_id}"


def parse_run_id(thread_id: str) -> int | None:
    match = _THREAD_RE.match(thread_id or "")
    return int(match.group(1)) if match else None
