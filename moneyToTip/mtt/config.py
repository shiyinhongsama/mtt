"""全局配置（环境变量前缀 MTT_）。

- 模型 API Key 为全局配置（BYOK），管理员持有，普通用户不接触（R-identity-09）
- 排期算法可切换：simple（默认，冷启动友好）→ fsrs（数据齐备后，R-schedule-04/05）
"""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MTT_", env_file=".env",
                                      env_file_encoding="utf-8")

    database_url: str = "sqlite:///mtt.db"
    data_dir: str = "./data"

    # PostgreSQL 连接（A1 保持默认 SQLite；A2 完成 baseline 后再切换生产默认值）
    db_pool_size: int = Field(default=10, ge=1, le=100)
    db_max_overflow: int = Field(default=20, ge=0, le=100)
    db_pool_timeout_seconds: int = Field(default=30, ge=1, le=300)
    db_statement_timeout_ms: int = Field(default=30_000, ge=0)
    db_pool_pre_ping: bool = True

    # BYOK：模型 Key 全局配置，不写死在代码里，可随时更换（R-data-04）
    model_api_key: str = ""
    model_base_url: str = ""
    model_name: str = ""
    # 结构化输出下发方式：json_object（多数 OpenAI 兼容端点）| json_schema（严格模式）| prompt（仅提示词）
    model_structured_mode: str = "json_object"
    # 单次 Agent Run 从入队到结束的总时限；超过且未开始的排队 run 会被直接失败
    agent_run_timeout_seconds: int = Field(default=600, ge=10)
    # 单次运行的模型/工具步数上限：默认 24 ≈ 设计文档的 8 个模型/工具循环（plan + 平均 2 个工具）
    agent_max_steps: int = Field(default=24, ge=2)
    # R2 审批卡片有效期；过期后批准会被判为 expired，run 回队让模型重新出预览
    agent_approval_ttl_hours: int = Field(default=72, ge=1)

    # 文档上传与单次生成上限；环境变量同名覆盖，前端通过 /agent/model/status 同步。
    agent_generation_max_count: int = Field(default=20, ge=1, le=100)
    agent_document_max_upload_bytes: int = Field(default=5 * 1024 * 1024, ge=1, le=50 * 1024 * 1024)

    # 启动时幂等创建管理员（Compose 用）；留空不自动创建。
    # 密码省略则随机生成并仅在首次创建时打印到容器日志；已有账号永不重置密码。
    admin_username: str = ""
    admin_password: str = ""

    schedule_algorithm: str = "simple"  # simple | fsrs

    # 前端构建产物路径（独立工程 moneyToTipApp / moneyToTipConsole，留空自动探测）
    webapp_dist: str = ""
    console_dist: str = ""


settings = Settings()
