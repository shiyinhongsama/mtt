"""题库 HTTP 与 Agent CLI 共用的输入模型。"""

from pydantic import BaseModel, Field

VALID_QTYPES = {"choice", "blank", "judge", "qa", "scenario"}


class QuestionCreate(BaseModel):
    stem: str
    answer: str
    qtype: str = "choice"
    options: list[str] = []
    explanation: str = ""
    source: str = ""
    tags: list[str] = []
    difficulty: int = Field(default=3, ge=1, le=5)
    category_id: int | None = None
    bank_id: int | None = None
    status: str = "pending"


class QuestionUpdate(BaseModel):
    stem: str | None = None
    answer: str | None = None
    qtype: str | None = None
    options: list[str] | None = None
    explanation: str | None = None
    source: str | None = None
    tags: list[str] | None = None
    difficulty: int | None = Field(default=None, ge=1, le=5)
    category_id: int | None = None
    bank_id: int | None = None


class CategoryCreate(BaseModel):
    name: str
    parent_id: int | None = None


class BankCreate(BaseModel):
    name: str
    description: str = ""


class BulkStatusUpdate(BaseModel):
    ids: list[int] = Field(default_factory=list, max_length=1000)
    all_filtered: bool = False
    excluded_ids: list[int] = Field(default_factory=list, max_length=1000)
    source_status: str | None = None
    q: str = ""
    bank_id: int | None = None
    category_id: int | None = None
    qtype: str | None = None
    difficulty: int | None = Field(default=None, ge=1, le=5)
    tags: list[str] = Field(default_factory=list)
    target_status: str
