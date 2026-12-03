"""LangGraph checkpointer 边界（A3）：thread_id 与 agentrun 的映射、连接与序列化策略。

- thread_id 只由服务端从 run.id 派生，客户端永远不能用它做授权；归属一律走应用表 owner。
- Postgres 用 PostgresSaver + strict msgpack（pickle_fallback=False，不允许任何自定义模块）；
  SQLite（本地/测试）不持久化 checkpoint，worker 照常运行。
- build_checkpointer 在 worker 启动时调用：连接池打开失败或 setup 失败都会直接抛错，不会静默降级。
"""

import re

from mtt.config import Settings, settings

THREAD_PREFIX = "agentrun:"
_THREAD_RE = re.compile(r"^agentrun:(\d+)$")


def thread_id_for(run_id: int) -> str:
    return f"{THREAD_PREFIX}{run_id}"


def parse_run_id(thread_id: str | None) -> int | None:
    match = _THREAD_RE.match(thread_id or "")
    return int(match.group(1)) if match else None


def psycopg_conninfo(url: str) -> str:
    """SQLAlchemy 的 postgresql+psycopg:// 前缀对 psycopg 无意义，去掉。"""
    return re.sub(r"^postgresql\+psycopg:", "postgresql:", url)


def strict_serde():
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

    return JsonPlusSerializer(allowed_msgpack_modules=None, pickle_fallback=False)


def build_checkpointer(config: Settings = settings):
    """Postgres → 已 setup 的 PostgresSaver；SQLite → None；其他方言明确拒绝。"""
    url = config.database_url
    if url.startswith("postgresql"):
        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg_pool import ConnectionPool

        pool = ConnectionPool(
            conninfo=psycopg_conninfo(url), min_size=1, max_size=2, open=True,
            timeout=config.db_pool_timeout_seconds,
            kwargs={"autocommit": True, "prepare_threshold": 0},
        )
        saver = PostgresSaver(pool, serde=strict_serde())
        saver.setup()  # 幂等：首次建表，之后只校验迁移版本
        return saver
    if url.startswith("sqlite"):
        return None
    raise ValueError(f"checkpointer 不支持的数据库方言：{url.split(':', 1)[0]}")
