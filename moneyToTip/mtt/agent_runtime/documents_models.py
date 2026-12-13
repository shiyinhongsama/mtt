"""文档、不可变解析版本、内容块与生成候选。"""

from datetime import datetime

from sqlmodel import Field, Index, SQLModel

from mtt.timeutil import utcnow


class AgentDocument(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id", index=True)
    raw_artifact_id: int = Field(foreign_key="agentartifact.id", index=True)
    title: str
    mime: str
    current_version_id: int | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class AgentDocumentVersion(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    document_id: int = Field(foreign_key="agentdocument.id", index=True)
    version: int = 1
    parser_name: str
    parser_version: str = "1"
    status: str = "ready"              # ready | needs_ocr | failed
    quality_report: str = "{}"
    created_at: datetime = Field(default_factory=utcnow)


class AgentDocumentBlock(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    document_version_id: int = Field(foreign_key="agentdocumentversion.id", index=True)
    ordinal: int
    kind: str = "paragraph"            # heading | paragraph | code | table | list_item
    text: str
    heading_path: str = "[]"           # JSON list[str]
    locator: str = "{}"               # JSON：line/page/paragraph/heading_path
    content_hash: str

    __table_args__ = (
        Index("uq_agentblock_version_ordinal", "document_version_id", "ordinal", unique=True),
    )


class AgentGenerationCandidate(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    run_id: int = Field(foreign_key="agentrun.id", index=True)
    owner_id: int = Field(foreign_key="user.id", index=True)
    document_version_id: int = Field(foreign_key="agentdocumentversion.id", index=True)
    block_id: int = Field(foreign_key="agentdocumentblock.id", index=True)
    bank_id: int | None = Field(default=None, foreign_key="questionbank.id")
    question: str                   # JSON：stem/answer/qtype/options/explanation/source/tags/difficulty
    evidence_quote: str
    locator: str = "{}"
    dedupe_hash: str
    duplicate_reason: str = ""
    status: str = "draft"           # draft | needs_fix | rejected | accepted
    accepted_question_id: int | None = Field(default=None, foreign_key="question.id")
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    __table_args__ = (
        Index("uq_agentcandidate_run_dedupe", "run_id", "dedupe_hash", unique=True),
    )
