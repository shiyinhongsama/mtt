"""学习计划范围的统一解析、归属校验与题目过滤。

范围只表达 OR：多题库/分类/标签各自取并集，三种类型互斥。
"""

import json
from dataclasses import dataclass

from sqlalchemy import or_
from sqlmodel import Session, select

from mtt.corpus.models import Category, Question, QuestionBank
from mtt.identity.models import User

SCOPE_TYPES = frozenset({"all", "bank", "category", "tag"})


@dataclass(frozen=True)
class Scope:
    type: str
    bank_ids: tuple[int, ...] = ()
    category_ids: tuple[int, ...] = ()
    tags: tuple[str, ...] = ()


def _unique(values: list[int | str]) -> tuple:
    return tuple(dict.fromkeys(values))


def normalize_scope(session: Session, user: User, scope_type: str,
                    bank_ids: list[int], category_ids: list[int], tags: list[str],
                    legacy_bank_id: int | None = None) -> Scope:
    if scope_type not in SCOPE_TYPES:
        raise ValueError("未知计划范围类型")
    if scope_type == "all" and legacy_bank_id is not None:
        scope_type = "bank"
    if scope_type == "all":
        if bank_ids or category_ids or tags:
            raise ValueError("全部题库不能同时选择题库、分类或标签")
        return Scope("all")
    if scope_type == "bank":
        if category_ids or tags:
            raise ValueError("题库范围不能同时选择分类或标签")
        ids = _unique(bank_ids or ([legacy_bank_id] if legacy_bank_id is not None else []))
        if not ids:
            raise ValueError("请至少选择一个题库")
        for bank_id in ids:
            bank = session.get(QuestionBank, bank_id)
            if bank is None or bank.owner_id != user.id:
                raise LookupError("bank not found")
        return Scope("bank", bank_ids=ids)
    if scope_type == "category":
        if bank_ids or tags:
            raise ValueError("分类范围不能同时选择题库或标签")
        ids = _unique(category_ids)
        if not ids:
            raise ValueError("请至少选择一个分类")
        for category_id in ids:
            category = session.get(Category, category_id)
            if category is None or category.owner_id != user.id:
                raise LookupError("category not found")
        return Scope("category", category_ids=ids)
    if bank_ids or category_ids:
        raise ValueError("标签范围不能同时选择题库或分类")
    normalized_tags = _unique([tag.strip() for tag in tags if tag.strip()])
    if not normalized_tags:
        raise ValueError("请至少选择一个标签")
    return Scope("tag", tags=normalized_tags)


def scope_from_plan(session: Session, user: User, plan) -> Scope:
    return normalize_scope(
        session, user, plan.scope_type,
        json.loads(plan.bank_ids), json.loads(plan.category_ids), json.loads(plan.tags),
        legacy_bank_id=plan.bank_id,
    )


def descendant_category_ids(session: Session, user: User, root_id: int) -> set[int]:
    categories = session.exec(select(Category).where(Category.owner_id == user.id)).all()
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


def scope_criteria(session: Session, user: User, scope: Scope):
    if scope.type == "all":
        return None
    if scope.type == "bank":
        return Question.bank_id.in_(scope.bank_ids)
    if scope.type == "category":
        ids = set().union(*(descendant_category_ids(session, user, root_id)
                            for root_id in scope.category_ids))
        return Question.category_id.in_(ids)
    # JSON 字符串中的带引号完整标签，避免 Java 误匹配 JavaScript。
    return or_(*[Question.tags.contains(json.dumps(tag, ensure_ascii=False)) for tag in scope.tags])


def question_matches_scope(session: Session, user: User, plan, question: Question) -> bool:
    scope = scope_from_plan(session, user, plan)
    if scope.type == "all":
        return True
    if scope.type == "bank":
        return question.bank_id in scope.bank_ids
    if scope.type == "category":
        ids = set().union(*(descendant_category_ids(session, user, root_id)
                            for root_id in scope.category_ids))
        return question.category_id in ids
    tags = set(json.loads(question.tags or "[]"))
    return any(tag in tags for tag in scope.tags)
