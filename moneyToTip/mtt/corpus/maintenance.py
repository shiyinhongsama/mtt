"""题库维护领域操作：CLI、Agent 工具与 Console 共用同一入口。

每个操作都在服务端重新校验 owner 与参数（D4）；失败时抛 MaintenanceError 并回滚，
不留下部分写入。错误码稳定，由 CLI 与 API 转成各自的外层格式。
"""

import json

from sqlmodel import Session, func, or_, select

from mtt.corpus import transfer
from mtt.corpus.models import Category, Question, QuestionBank
from mtt.corpus.schemas import VALID_QTYPES, BulkStatusUpdate, QuestionCreate, QuestionUpdate
from mtt.corpus.service import create_question, ensure_default_bank, to_dict
from mtt.corpus.validation import validate_question

STATUSES = frozenset({"pending", "active", "flagged", "suspended"})
EXPORT_FORMATS = frozenset({"json", "csv"})
# 只有改动这些字段才重新做完整性校验；不完整的 pending 题仍允许改备注、难度等元数据。
CONTENT_FIELDS = frozenset({"stem", "answer", "qtype", "options", "source"})


class MaintenanceError(Exception):
    """领域校验失败；code 稳定供调用方映射，message 面向用户。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def owned_bank(session: Session, owner_id: int, bank_id: int) -> QuestionBank:
    bank = transfer.owned_bank(session, owner_id, bank_id)
    if bank is None:
        raise MaintenanceError("bank_not_found", f"题库不存在或不属于当前账号：{bank_id}")
    return bank


def owned_category(session: Session, owner_id: int, category_id: int | None) -> None:
    if category_id is None:
        return
    category = session.get(Category, category_id)
    if category is None or category.owner_id != owner_id:
        raise MaintenanceError("category_not_found", f"分类不存在或不属于当前账号：{category_id}")


def owned_question(session: Session, owner_id: int, question_id: int) -> Question:
    question = session.get(Question, question_id)
    if question is None or question.owner_id != owner_id:
        raise MaintenanceError("question_not_found", f"题目不存在或不属于当前账号：{question_id}")
    return question


def question_dict(question: Question) -> dict:
    return {**to_dict(question), "created_at": question.created_at.isoformat()}


def list_banks(session: Session, owner_id: int) -> list[dict]:
    """列出账号的题库与 active 题数；默认题库缺失时顺手补齐。"""
    rows = session.exec(select(QuestionBank).where(QuestionBank.owner_id == owner_id)
                        .order_by(QuestionBank.id)).all()
    if not any(row.is_default for row in rows):
        rows.append(ensure_default_bank(session, owner_id))
    counts = dict(session.exec(
        select(Question.bank_id, func.count())
        .where(Question.owner_id == owner_id, Question.status == "active")
        .group_by(Question.bank_id)
    ).all())
    return [{"id": row.id, "name": row.name, "description": row.description,
             "is_default": row.is_default, "question_count": counts.get(row.id, 0)} for row in rows]


def create_bank(session: Session, owner_id: int, name: str, description: str = "") -> dict:
    """创建题库；同名题库明确失败，避免重复创建。"""
    if not name.strip():
        raise MaintenanceError("invalid_bank", "题库名称不能为空")
    existing = session.exec(select(QuestionBank).where(
        QuestionBank.owner_id == owner_id, QuestionBank.name == name.strip())).first()
    if existing:
        raise MaintenanceError("duplicate_bank", f"同名题库已存在：{existing.id}")
    bank = QuestionBank(owner_id=owner_id, name=name.strip(), description=description)
    session.add(bank)
    session.commit()
    session.refresh(bank)
    return {"id": bank.id, "name": bank.name, "description": bank.description}


def rename_bank(session: Session, owner_id: int, bank_id: int, name: str,
                 description: str | None = None) -> dict:
    """重命名题库；同名题库明确失败，描述传 None 表示不改。"""
    if not name.strip():
        raise MaintenanceError("invalid_bank", "题库名称不能为空")
    bank = owned_bank(session, owner_id, bank_id)
    existing = session.exec(select(QuestionBank).where(
        QuestionBank.owner_id == owner_id, QuestionBank.name == name.strip(),
        QuestionBank.id != bank_id)).first()
    if existing:
        raise MaintenanceError("duplicate_bank", f"同名题库已存在：{existing.id}")
    bank.name = name.strip()
    if description is not None:
        bank.description = description
    session.add(bank)
    session.commit()
    session.refresh(bank)
    return {"id": bank.id, "name": bank.name, "description": bank.description, "is_default": bank.is_default}


def list_categories(session: Session, owner_id: int) -> list[dict]:
    """分类树；孤儿节点（父分类被删）按根节点展示。"""
    categories = session.exec(select(Category).where(Category.owner_id == owner_id)
                              .order_by(Category.id)).all()
    nodes = {c.id: {"id": c.id, "name": c.name, "children": []} for c in categories}
    roots: list[dict] = []
    for category in categories:
        if category.parent_id and category.parent_id in nodes:
            nodes[category.parent_id]["children"].append(nodes[category.id])
        else:
            roots.append(nodes[category.id])
    return roots


def create_category(session: Session, owner_id: int, name: str, parent_id: int | None = None) -> dict:
    if not name.strip():
        raise MaintenanceError("invalid_input", "分类名称不能为空")
    owned_category(session, owner_id, parent_id)
    category = Category(owner_id=owner_id, name=name.strip(), parent_id=parent_id)
    session.add(category)
    session.commit()
    session.refresh(category)
    return {"id": category.id, "name": category.name, "parent_id": category.parent_id}


def search_questions(session: Session, owner_id: int, *, q: str = "", bank_id: int | None = None,
                     status: str | None = None, limit: int = 20, offset: int = 0) -> dict:
    """按关键词、题库和状态检索题目，结果按最近创建排序。"""
    if not 1 <= limit <= 100 or offset < 0:
        raise MaintenanceError("invalid_pagination", "limit 必须为 1..100，offset 不能小于 0")
    if status is not None and status not in STATUSES:
        raise MaintenanceError("invalid_status", f"status 必须是：{', '.join(sorted(STATUSES))}")
    filters = [Question.owner_id == owner_id]
    if q.strip():
        keyword = q.strip()
        filters.append(or_(Question.stem.contains(keyword), Question.answer.contains(keyword),
                           Question.source.contains(keyword), Question.tags.contains(keyword)))
    if bank_id is not None:
        owned_bank(session, owner_id, bank_id)
        filters.append(Question.bank_id == bank_id)
    if status is not None:
        filters.append(Question.status == status)
    total = session.exec(select(func.count()).select_from(Question).where(*filters)).one()
    rows = session.exec(select(Question).where(*filters)
                        .order_by(Question.id.desc()).limit(limit).offset(offset)).all()
    return {"items": [question_dict(row) for row in rows],
            "total": total, "limit": limit, "offset": offset}


def get_question(session: Session, owner_id: int, question_id: int) -> dict:
    return question_dict(owned_question(session, owner_id, question_id))


def add_question(session: Session, owner_id: int, payload: QuestionCreate) -> dict:
    """新增题目，默认 pending；同题库同题面答案拒绝；active 前先过完整性校验。"""
    if payload.qtype not in VALID_QTYPES:
        raise MaintenanceError("invalid_qtype", f"qtype 必须是：{', '.join(sorted(VALID_QTYPES))}")
    if payload.status not in STATUSES:
        raise MaintenanceError("invalid_status", f"status 必须是：{', '.join(sorted(STATUSES))}")
    if payload.bank_id is not None:
        owned_bank(session, owner_id, payload.bank_id)
    bank_id = payload.bank_id or ensure_default_bank(session, owner_id).id
    owned_category(session, owner_id, payload.category_id)
    duplicate = session.exec(select(Question).where(
        Question.owner_id == owner_id, Question.bank_id == bank_id,
        Question.stem == payload.stem, Question.answer == payload.answer)).first()
    if duplicate:
        raise MaintenanceError("duplicate_question", f"相同题面和答案已存在：{duplicate.id}")
    if payload.status == "active":
        candidate = Question(
            owner_id=owner_id, stem=payload.stem, answer=payload.answer,
            qtype=payload.qtype, options=json.dumps(payload.options, ensure_ascii=False),
            source=payload.source,
        )
        errors = validate_question(candidate)
        if errors:
            raise MaintenanceError("invalid_question", "；".join(errors))
    question = create_question(
        session, owner_id=owner_id, stem=payload.stem, answer=payload.answer,
        qtype=payload.qtype, options=payload.options, explanation=payload.explanation,
        source=payload.source, tags=payload.tags, difficulty=payload.difficulty,
        category_id=payload.category_id, bank_id=bank_id, status=payload.status,
    )
    return question_dict(question)


def edit_question(session: Session, owner_id: int, question_id: int, payload: QuestionUpdate) -> dict:
    """部分更新题目；改动内容字段后重新校验完整性，失败回滚不落库。"""
    values = payload.model_dump(exclude_unset=True)
    if not values:
        raise MaintenanceError("invalid_input", "至少提供一个需要修改的字段")
    if payload.qtype is not None and payload.qtype not in VALID_QTYPES:
        raise MaintenanceError("invalid_qtype", f"qtype 必须是：{', '.join(sorted(VALID_QTYPES))}")
    question = owned_question(session, owner_id, question_id)
    if "bank_id" in values and values["bank_id"] is not None:
        owned_bank(session, owner_id, values["bank_id"])
    owned_category(session, owner_id, values.get("category_id"))
    for field, value in values.items():
        if field in ("options", "tags") and value is not None:
            value = json.dumps(value, ensure_ascii=False)
        setattr(question, field, value)
    errors = validate_question(question)
    if errors and CONTENT_FIELDS & values.keys():
        session.rollback()
        raise MaintenanceError("invalid_question", "；".join(errors))
    session.add(question)
    session.commit()
    session.refresh(question)
    return question_dict(question)


def set_question_status(session: Session, owner_id: int, question_id: int, status: str) -> dict:
    """维护 pending/active/flagged/suspended；active 前必须通过完整性校验。"""
    if status not in STATUSES:
        raise MaintenanceError("invalid_status", f"status 必须是：{', '.join(sorted(STATUSES))}")
    question = owned_question(session, owner_id, question_id)
    if status == "active":
        errors = validate_question(question)
        if errors:
            raise MaintenanceError("invalid_question", "；".join(errors))
    question.status = status
    session.add(question)
    session.commit()
    return {"id": question.id, "status": question.status}


def import_bank(session: Session, owner_id: int, bank_id: int, filename: str, content: bytes) -> dict:
    """事务化导入题库，返回完整的新增、去重与待修正报告。"""
    bank = owned_bank(session, owner_id, bank_id)
    try:
        return transfer.import_bank_file(session, owner_id, bank, filename, content)
    except ValueError as exc:
        raise MaintenanceError("invalid_import", str(exc)) from exc


def export_bank(session: Session, owner_id: int, bank_id: int, fmt: str) -> bytes:
    """导出原始 JSON/CSV；不含学习记录。"""
    if fmt not in EXPORT_FORMATS:
        raise MaintenanceError("invalid_format", "format 只支持 json 或 csv")
    bank = owned_bank(session, owner_id, bank_id)
    if fmt == "json":
        return json.dumps(transfer.export_bank_json(session, owner_id, bank),
                          ensure_ascii=False, indent=2).encode("utf-8")
    return transfer.export_bank_csv(session, owner_id, bank).encode("utf-8-sig")


def descendant_category_ids(session: Session, owner_id: int, root_id: int) -> set[int]:
    owned_category(session, owner_id, root_id)
    categories = session.exec(select(Category).where(Category.owner_id == owner_id)).all()
    children: dict[int | None, list[int]] = {}
    for category in categories:
        children.setdefault(category.parent_id, []).append(category.id)
    ids = {root_id}
    stack = [root_id]
    while stack:
        for child_id in children.get(stack.pop(), []):
            if child_id not in ids:
                ids.add(child_id)
                stack.append(child_id)
    return ids


def filtered_questions(session: Session, owner_id: int, *, status: str | None = None,
                       bank_id: int | None = None, qtype: str | None = None,
                       category_id: int | None = None, difficulty: int | None = None,
                       q: str | None = None, tags: list[str] | None = None):
    """列表与批量状态操作共用的 owner 筛选；空 status 表示全部状态。"""
    if status is not None and status and status not in STATUSES:
        raise MaintenanceError("invalid_status", f"未知状态：{status}")
    if bank_id is not None:
        owned_bank(session, owner_id, bank_id)
    stmt = select(Question).where(Question.owner_id == owner_id)
    if status:
        stmt = stmt.where(Question.status == status)
    if bank_id is not None:
        stmt = stmt.where(Question.bank_id == bank_id)
    if qtype:
        stmt = stmt.where(Question.qtype == qtype)
    if difficulty is not None:
        stmt = stmt.where(Question.difficulty == difficulty)
    if category_id is not None:
        stmt = stmt.where(Question.category_id.in_(descendant_category_ids(session, owner_id, category_id)))
    if q and q.strip():
        keyword = q.strip()
        stmt = stmt.where(or_(Question.stem.contains(keyword),
                              Question.answer.contains(keyword), Question.tags.contains(keyword)))
    if tags:
        stmt = stmt.where(or_(*[Question.tags.contains(json.dumps(tag, ensure_ascii=False))
                                for tag in tags]))
    return stmt


def bulk_set_question_status(session: Session, owner_id: int, payload: BulkStatusUpdate) -> dict:
    """批量维护状态；允许部分失败并保留学习历史，单题失败不影响其他有效项。"""
    if payload.target_status not in STATUSES:
        raise MaintenanceError("invalid_status", f"未知目标状态：{payload.target_status}")
    excluded = set(payload.excluded_ids)
    if payload.all_filtered:
        stmt = filtered_questions(
            session, owner_id, status=payload.source_status, bank_id=payload.bank_id,
            qtype=payload.qtype, category_id=payload.category_id,
            difficulty=payload.difficulty, q=payload.q, tags=payload.tags,
        )
        rows = [row for row in session.exec(stmt).all() if row.id not in excluded]
        failures = []
        requested_count = len(rows)
    else:
        ids = list(dict.fromkeys(payload.ids))
        if not ids:
            raise MaintenanceError("invalid_input", "至少选择一道题")
        rows = session.exec(select(Question).where(
            Question.owner_id == owner_id, Question.id.in_(ids))).all()
        by_id = {row.id: row for row in rows}
        failures = [{"id": question_id, "stem": "", "reason": "题目不存在"}
                    for question_id in ids if question_id not in by_id]
        rows = [by_id[question_id] for question_id in ids if question_id in by_id]
        requested_count = len(ids)
    if len(rows) > 1000:
        raise MaintenanceError("bulk_limit", "一次最多处理 1000 道，请缩小筛选范围")

    changed: list[int] = []
    unchanged: list[int] = []
    for question in rows:
        if question.status == payload.target_status:
            unchanged.append(question.id)
            continue
        if payload.target_status == "active":
            errors = validate_question(question)
            if errors:
                failures.append({"id": question.id, "stem": question.stem,
                                 "reason": "；".join(errors)})
                continue
        question.status = payload.target_status
        session.add(question)
        changed.append(question.id)
    session.commit()
    return {"matched": requested_count,
            "target_status": payload.target_status, "changed_ids": changed,
            "unchanged_ids": unchanged, "failures": failures}
