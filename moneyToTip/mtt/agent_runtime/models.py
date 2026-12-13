"""Agent Runtime 业务表：会话、消息、运行、步骤、审批与产物。

LangGraph checkpointer 只保存图执行状态（D3）；Run、审批、副作用与审计的事实在这些表里。
每张表都带 owner_id，或通过 session/run 严格关联到 owner；客户端不能用 thread_id 做授权。
"""

from datetime import datetime

from sqlmodel import Field, Index, SQLModel

from mtt.timeutil import utcnow
from mtt.agent_runtime.documents_models import (  # noqa: F401  注册 SQLModel metadata
    AgentDocument,
    AgentDocumentBlock,
    AgentDocumentVersion,
    AgentGenerationCandidate,
)

SESSION_MODES = ("auto", "chat", "manage", "research", "generate")
MESSAGE_ROLES = ("user", "assistant", "system", "tool")
MESSAGE_STATUSES = ("pending", "complete", "failed")
RUN_STATUSES = ("queued", "running", "waiting_approval", "succeeded", "failed", "cancelled")
STEP_TYPES = ("route", "model", "tool", "approval")
STEP_STATUSES = ("pending", "running", "succeeded", "failed", "skipped")
APPROVAL_STATUSES = ("pending", "approved", "rejected", "expired")
RISK_LEVELS = ("R0", "R1", "R2")  # R3 永不开放，不设列值


class AgentSession(SQLModel, table=True):
    """一次 Console 对话；固定题库与摘要覆盖边界供记忆层（Milestone C）使用。"""

    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id", index=True)
    title: str = ""
    mode: str = "auto"                                        # SESSION_MODES
    bank_id: int | None = Field(default=None, foreign_key="questionbank.id")
    summary: str = ""
    summary_upto_message_id: int | None = Field(default=None)  # 摘要覆盖到哪条消息；更早的可被裁剪
    archived_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class AgentRun(SQLModel, table=True):
    """一次用户触发的执行；数据库队列、租约与心跳的事实源（设计 §4.2、D2）。"""

    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id", index=True)
    session_id: int = Field(foreign_key="agentsession.id", index=True)
    status: str = Field(default="queued", index=True)         # RUN_STATUSES
    intent: str = ""                                          # 路由后的意图（设计 §4.1）
    mode: str = "auto"
    model: str = ""                                           # 实际使用的模型 profile

    max_steps: int = 24
    step_count: int = 0
    deadline_at: datetime | None = None                       # 总运行时限
    usage: str = "{}"                                         # JSON：input/output tokens 等
    result: str = "{}"                                        # JSON：最终消息与已完成的副作用列表
    error: str = ""                                           # JSON：{code, message}

    cancel_requested: bool = False                            # 协作式取消：在下一个模型/工具边界停止
    lease_owner: str = ""                                     # 领取该 run 的 worker 标识；空表示未领取
    lease_expires_at: datetime | None = None
    heartbeat_at: datetime | None = None

    created_at: datetime = Field(default_factory=utcnow)
    started_at: datetime | None = None
    finished_at: datetime | None = None


class AgentArtifact(SQLModel, table=True):
    """产物元数据；二进制内容放 mt-data 下按用户隔离的目录，数据库只存 key 与校验和。"""

    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id", index=True)
    type: str                                                 # bank_export | import_report | document_raw | ...
    storage_key: str = ""
    mime: str = "application/octet-stream"
    size: int = 0
    sha256: str = ""
    meta: str = "{}"                                          # JSON
    created_at: datetime = Field(default_factory=utcnow)


class AgentMessage(SQLModel, table=True):
    """会话消息；用户消息以 (session_id, client_message_id) 幂等，assistant/tool 消息由 run 产生。"""

    id: int | None = Field(default=None, primary_key=True)
    session_id: int = Field(foreign_key="agentsession.id", index=True)
    run_id: int | None = Field(default=None, foreign_key="agentrun.id", index=True)
    role: str                                                 # MESSAGE_ROLES
    parts: str = "[]"                                         # JSON list[{type: text|artifact, ...}]
    client_message_id: str | None = Field(default=None, index=True)
    status: str = "complete"                                  # MESSAGE_STATUSES
    created_at: datetime = Field(default_factory=utcnow)

    __table_args__ = (
        Index("uq_agentmessage_session_client", "session_id", "client_message_id", unique=True),
    )


class AgentStep(SQLModel, table=True):
    """Run 内的一个模型/工具/审批步骤；参数只存摘要，完整 payload 随审批或 artifact 保存。"""

    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(foreign_key="agentrun.id", index=True)
    seq: int
    type: str                                                 # STEP_TYPES
    tool: str = ""
    args_summary: str = "{}"                                  # JSON
    artifact_id: int | None = Field(default=None, foreign_key="agentartifact.id")
    status: str = "pending"                                   # STEP_STATUSES
    duration_ms: int | None = None
    error: str = ""
    created_at: datetime = Field(default_factory=utcnow)

    __table_args__ = (
        Index("uq_agentstep_run_seq", "run_id", "seq", unique=True),
    )


class AgentApproval(SQLModel, table=True):
    """R2 正式写入的审批卡片：payload 与 hash 创建后不可变，批准时重新校验（设计 §5.2）。"""

    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(foreign_key="agentrun.id", index=True)
    owner_id: int = Field(foreign_key="user.id", index=True)
    action: str                                               # 如 questions.set_status、transfer.apply
    payload: str                                              # JSON
    payload_hash: str
    risk: str = "R2"                                          # RISK_LEVELS
    status: str = Field(default="pending", index=True)        # APPROVAL_STATUSES
    expires_at: datetime | None = None
    decided_by: int | None = Field(default=None, foreign_key="user.id")
    decided_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)


class AgentEvent(SQLModel, table=True):
    """Run 事件日志：先落库再经 SSE 发送，断线后按 (run_id, id > Last-Event-ID) 续传。"""

    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(foreign_key="agentrun.id", index=True)
    type: str                                                 # run.status | message.delta | message.completed | step.* | approval.required | error
    data: str = "{}"                                         # JSON
    created_at: datetime = Field(default_factory=utcnow)

    __table_args__ = (
        Index("ix_agentevent_run_id_id", "run_id", "id"),
    )
