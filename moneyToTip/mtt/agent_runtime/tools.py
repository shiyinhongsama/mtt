"""Agent 工具注册表（设计 §5.1）：只暴露当前用户可用的题库维护能力，参数严格校验。

- 每个工具的参数是 Pydantic strict 模型：未知字段、类型不符直接失败；owner 永远来自 run，不来自模型。
- R0/R1 工具提供 run()；R2 工具提供 preview()（只生成审批卡片，不写入）与 apply()（批准后由 worker 执行）。
- R3（物理删除有历史题、清库、凭证、任意路径/shell/SQL、模型 Key、他人数据）永不注册。
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlmodel import Session, select

from mtt.agent_runtime import artifacts
from mtt.corpus import maintenance, transfer
from mtt.corpus.maintenance import MaintenanceError, owned_bank, owned_question
from mtt.corpus.models import Question
from mtt.corpus.schemas import QuestionCreate, QuestionUpdate


class ToolError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# ---------- 参数模型（strict：类型不符、未知字段都失败） ----------

class Params(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


QType = Literal["choice", "blank", "judge", "qa", "scenario"]
Status = Literal["pending", "active", "flagged", "suspended"]


class BanksList(Params):
    pass


class BanksCreate(Params):
    name: str
    description: str = ""


class BanksRename(Params):
    bank_id: int
    name: str
    description: str | None = None


class BanksExport(Params):
    bank_id: int
    format: Literal["json", "csv"] = "json"


class QuestionsSearch(Params):
    q: str = ""
    bank_id: int | None = None
    status: Status | None = None
    limit: int = Field(20, ge=1, le=50)
    offset: int = Field(0, ge=0)


class QuestionsGet(Params):
    question_id: int


class QuestionsCreate(Params):
    """R1 可逆草稿：status 固定 pending，不接受 owner_id / status 字段。"""

    bank_id: int | None = None
    stem: str
    answer: str
    qtype: QType = "choice"
    options: list[str] = Field(default_factory=list)
    explanation: str = ""
    source: str = ""
    tags: list[str] = Field(default_factory=list)
    difficulty: int = Field(3, ge=1, le=5)
    category_id: int | None = None


class QuestionsUpdate(Params):
    question_id: int
    stem: str | None = None
    answer: str | None = None
    qtype: QType | None = None
    options: list[str] | None = None
    explanation: str | None = None
    source: str | None = None
    tags: list[str] | None = None
    difficulty: int | None = Field(None, ge=1, le=5)
    category_id: int | None = None
    bank_id: int | None = None


class QuestionsSetStatus(Params):
    question_ids: list[int] = Field(min_length=1, max_length=200)
    status: Status


class CategoriesTree(Params):
    pass


class CategoriesCreate(Params):
    name: str
    parent_id: int | None = None


class TransferImportPreview(Params):
    artifact_id: int
    bank_id: int


class TransferImportApply(Params):
    artifact_id: int
    bank_id: int


# ---------- 工具定义 ----------

@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    risk: str | Callable[[Session, int, BaseModel], str]
    params: type[BaseModel]
    run: Callable[[Session, int, BaseModel], dict] | None = None
    preview: Callable[[Session, int, BaseModel], dict] | None = None
    apply: Callable[[Session, int, BaseModel], dict] | None = None


def _banks_list(s: Session, o: int, a: BanksList) -> dict:
    return {"banks": maintenance.list_banks(s, o)}


def _banks_create(s: Session, o: int, a: BanksCreate) -> dict:
    return maintenance.create_bank(s, o, a.name, a.description)


def _banks_rename(s: Session, o: int, a: BanksRename) -> dict:
    return maintenance.rename_bank(s, o, a.bank_id, a.name, a.description)


def _banks_export(s: Session, o: int, a: BanksExport) -> dict:
    bank = owned_bank(s, o, a.bank_id)
    content = maintenance.export_bank(s, o, a.bank_id, a.format)
    artifact = artifacts.store(s, o, type="bank_export", filename=f"{bank.name}.{a.format}", content=content,
                               mime="application/json" if a.format == "json" else "text/csv",
                               meta={"bank_id": bank.id, "format": a.format})
    return {"artifact_id": artifact.id, "filename": safe_name(artifact), "bytes": artifact.size,
            "download_url": f"/api/v1/agent/artifacts/{artifact.id}"}


def safe_name(artifact) -> str:
    return json.loads(artifact.meta or "{}").get("filename", "artifact")


def _questions_search(s: Session, o: int, a: QuestionsSearch) -> dict:
    return maintenance.search_questions(s, o, q=a.q, bank_id=a.bank_id, status=a.status,
                                        limit=a.limit, offset=a.offset)


def _questions_get(s: Session, o: int, a: QuestionsGet) -> dict:
    return maintenance.get_question(s, o, a.question_id)


def _questions_create(s: Session, o: int, a: QuestionsCreate) -> dict:
    return maintenance.add_question(s, o, QuestionCreate(
        stem=a.stem, answer=a.answer, qtype=a.qtype, options=a.options, explanation=a.explanation,
        source=a.source, tags=a.tags, difficulty=a.difficulty, category_id=a.category_id,
        bank_id=a.bank_id, status="pending"))


def _question_statuses(s: Session, o: int, ids: list[int]) -> dict[int, str]:
    rows = s.exec(select(Question).where(Question.owner_id == o, Question.id.in_(list(ids)))).all()
    return {question.id: question.status for question in rows}


def _risk_update(s: Session, o: int, a: QuestionsUpdate) -> str:
    return "R2" if _question_statuses(s, o, [a.question_id]).get(a.question_id) == "active" else "R1"


def _risk_set_status(s: Session, o: int, a: QuestionsSetStatus) -> str:
    return "R2" if a.status == "active" or "active" in _question_statuses(s, o, a.question_ids).values() else "R1"


def _json_fields(question: Question, field: str):
    return json.loads(getattr(question, field) or "[]") if field in ("options", "tags") else getattr(question, field)


def _questions_update_preview(s: Session, o: int, a: QuestionsUpdate) -> dict:
    question = owned_question(s, o, a.question_id)
    after = a.model_dump(exclude_unset=True, exclude={"question_id"})
    before = {field: _json_fields(question, field) for field in after}
    return {"question_id": question.id, "bank_id": question.bank_id, "stem": question.stem[:120],
            "before": before, "after": after, "count": 1}


def _questions_update_apply(s: Session, o: int, a: QuestionsUpdate) -> dict:
    return maintenance.edit_question(
        s, o, a.question_id, QuestionUpdate(**a.model_dump(exclude_unset=True, exclude={"question_id"})))


def _set_status_preview(s: Session, o: int, a: QuestionsSetStatus) -> dict:
    statuses = _question_statuses(s, o, a.question_ids)
    changes, missing, unchanged = [], [], 0
    for question_id in dict.fromkeys(a.question_ids):
        if question_id not in statuses:
            missing.append(question_id)
        elif statuses[question_id] == a.status:
            unchanged += 1
        else:
            changes.append({"question_id": question_id, "before": {"status": statuses[question_id]},
                            "after": {"status": a.status}})
    return {"status": a.status, "count": len(changes), "changes": changes[:50],
            "missing": missing, "unchanged": unchanged}


def _set_status_apply(s: Session, o: int, a: QuestionsSetStatus) -> dict:
    confirmed, failures = [], []
    for question_id in dict.fromkeys(a.question_ids):
        try:
            maintenance.set_question_status(s, o, question_id, a.status)
            confirmed.append(question_id)
        except MaintenanceError as exc:
            failures.append({"question_id": question_id, "code": exc.code, "message": exc.message})
    return {"status": a.status, "confirmed": confirmed, "failures": failures}


def _categories_tree(s: Session, o: int, a: CategoriesTree) -> dict:
    return {"tree": maintenance.list_categories(s, o)}


def _categories_create(s: Session, o: int, a: CategoriesCreate) -> dict:
    return maintenance.create_category(s, o, a.name, a.parent_id)


def _import_source(s: Session, o: int, artifact_id: int) -> tuple[str, bytes]:
    artifact = artifacts.get_artifact(s, o, artifact_id)
    if artifact.type != "bank_import":
        raise ToolError("invalid_artifact", "只能导入 bank_import 类型的上传文件")
    return safe_name(artifact), artifacts.read_bytes(artifact)


def _import_preview(s: Session, o: int, a: TransferImportPreview) -> dict:
    filename, content = _import_source(s, o, a.artifact_id)
    bank = owned_bank(s, o, a.bank_id)
    try:
        report = transfer.preview_bank_file(s, o, bank, filename, content)
    except ValueError as exc:
        raise MaintenanceError("invalid_import", str(exc)) from exc
    return {"bank_id": bank.id, "bank": bank.name, "artifact_id": a.artifact_id,
            "filename": filename, "report": report}


def _import_apply(s: Session, o: int, a: TransferImportApply) -> dict:
    filename, content = _import_source(s, o, a.artifact_id)
    return maintenance.import_bank(s, o, a.bank_id, filename, content)


REGISTRY: dict[str, Tool] = {}


def _register(tool: Tool) -> Tool:
    REGISTRY[tool.name] = tool
    return tool


_register(Tool("banks_list", "列出当前账号的题库及其中复习中的题目数。", "R0", BanksList, run=_banks_list))
_register(Tool("banks_create", "创建一个新题库；同名会失败。", "R1", BanksCreate, run=_banks_create))
_register(Tool("banks_rename", "重命名题库，可选修改描述。", "R1", BanksRename, run=_banks_rename))
_register(Tool("banks_export", "把题库导出为 JSON/CSV 文件产物，返回下载链接。", "R0", BanksExport, run=_banks_export))
_register(Tool("questions_search", "按关键词、题库、状态检索题目，按最近创建排序。", "R0", QuestionsSearch,
               run=_questions_search))
_register(Tool("questions_get", "读取一道题的完整字段。", "R0", QuestionsGet, run=_questions_get))
_register(Tool("questions_create", "新增一道题到预览区（pending，不进复习队列）。", "R1", QuestionsCreate,
               run=_questions_create))
_register(Tool("questions_update", "部分更新一道题；改复习中（active）的题需要审批。", _risk_update, QuestionsUpdate,
               run=_questions_update_apply, preview=_questions_update_preview, apply=_questions_update_apply))
_register(Tool("questions_set_status", "批量设置题目状态；确认 active 或改动复习中的题需要审批。", _risk_set_status,
               QuestionsSetStatus, run=_set_status_apply, preview=_set_status_preview, apply=_set_status_apply))
_register(Tool("categories_tree", "列出分类树。", "R0", CategoriesTree, run=_categories_tree))
_register(Tool("categories_create", "创建分类，可指定父分类。", "R1", CategoriesCreate, run=_categories_create))
_register(Tool("transfer_import_preview", "解析已上传的导入文件并报告新增/重复/无效行，不写入。", "R0",
               TransferImportPreview, run=_import_preview))
_register(Tool("transfer_import_apply", "把已上传的导入文件事务化写入题库（先预览，再审批）。", "R2",
               TransferImportApply, preview=_import_preview, apply=_import_apply))


# ---------- 对外 ----------

def build_args(name: str, raw: dict | None) -> BaseModel:
    tool = REGISTRY.get(name)
    if tool is None:
        raise ToolError("unknown_tool", f"未注册的工具：{name}")
    try:
        return tool.params.model_validate(raw or {})
    except ValidationError as exc:
        details = "; ".join(f"{'.'.join(map(str, item['loc']))}: {item['msg']}" for item in exc.errors())
        raise ToolError("invalid_arguments", details) from exc


def tool_schemas() -> list[dict]:
    """OpenAI 兼容的 tools 定义；只暴露当前用户可用的工具（全部 owner 限定）。"""
    return [{"type": "function", "function": {"name": tool.name, "description": tool.description,
                                               "parameters": tool.params.model_json_schema()}}
            for tool in REGISTRY.values()]


__all__ = ["REGISTRY", "Tool", "ToolError", "build_args", "tool_schemas"]
