"""训练计划接口：每日目标 + 加练（百词斩式玩法，§16.2 一等公民）。"""

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlmodel import Session, func, select

from mtt.corpus.models import Question
from mtt.db import get_session
from mtt.deps import get_current_user
from mtt.identity.models import User, UserPreference
from mtt.schedule.models import Plan, ReviewLog
from mtt.schedule.scope import normalize_scope, scope_criteria, scope_from_plan
from mtt.timeutil import local_day_start_utc

router = APIRouter(prefix="/plans", tags=["schedule"])
ACTIVE_PLANS_KEY = "active_plan_ids"


class ActivePlans(BaseModel):
    plan_ids: list[int]


def get_active_plan_ids(session: Session, user: User) -> list[int]:
    preference = session.exec(select(UserPreference).where(
        UserPreference.user_id == user.id, UserPreference.key == ACTIVE_PLANS_KEY)).first()
    if preference is None:
        return []
    try:
        value = json.loads(preference.value)
        return [int(item) for item in value] if isinstance(value, list) else []
    except (TypeError, ValueError, json.JSONDecodeError):
        return []


@router.get("/active")
def read_active_plans(user: User = Depends(get_current_user),
                      session: Session = Depends(get_session)) -> dict:
    return {"plan_ids": get_active_plan_ids(session, user)}


@router.put("/active")
def replace_active_plans(payload: ActivePlans, user: User = Depends(get_current_user),
                         session: Session = Depends(get_session)) -> dict:
    plan_ids = list(dict.fromkeys(payload.plan_ids))
    owned = session.exec(select(Plan.id).where(
        Plan.owner_id == user.id, Plan.id.in_(plan_ids))).all() if plan_ids else []
    if len(owned) != len(plan_ids):
        raise HTTPException(404, "plan not found")
    preference = session.exec(select(UserPreference).where(
        UserPreference.user_id == user.id, UserPreference.key == ACTIVE_PLANS_KEY)).first()
    if preference is None:
        preference = UserPreference(user_id=user.id, key=ACTIVE_PLANS_KEY, value="[]")
    preference.value = json.dumps(plan_ids)
    session.add(preference)
    session.commit()
    return {"plan_ids": plan_ids}


class PlanCreate(BaseModel):
    name: str
    scope_type: str = "all"
    bank_id: int | None = None  # 兼容旧单题库请求
    bank_ids: list[int] = []
    category_ids: list[int] = []
    tags: list[str] = []
    daily_goal: int = Field(default=10, ge=1, le=200)


def _scope_from_payload(session: Session, user: User, payload: PlanCreate):
    try:
        return normalize_scope(
            session, user, payload.scope_type,
            payload.bank_ids, payload.category_ids, payload.tags,
            legacy_bank_id=payload.bank_id,
        )
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def _plan_progress(session: Session, user: User, plan: Plan) -> int:
    """今日在计划内完成的不同题目数；重复复习和 AI 求助不计入。"""
    stmt = (
        select(func.count(func.distinct(ReviewLog.question_id)))
        .select_from(ReviewLog)
        .join(Question, Question.id == ReviewLog.question_id)
        .where(
            ReviewLog.user_id == user.id,
            ReviewLog.is_help_request == False,  # noqa: E712
            ReviewLog.reviewed_at >= local_day_start_utc(),
        )
    )
    scope = scope_from_plan(session, user, plan)
    legacy = ReviewLog.plan_id.is_(None)
    criteria = scope_criteria(session, user, scope)
    if criteria is not None:
        legacy = legacy & criteria
    stmt = stmt.where(or_(ReviewLog.plan_id == plan.id, legacy))
    return session.exec(stmt).one()


def _plan_dict(session: Session, user: User, plan: Plan) -> dict:
    done = _plan_progress(session, user, plan)
    scope = scope_from_plan(session, user, plan)
    return {
        "id": plan.id, "name": plan.name, "bank_id": plan.bank_id,
        "scope_type": scope.type, "bank_ids": list(scope.bank_ids),
        "category_ids": list(scope.category_ids), "tags": list(scope.tags),
        "daily_goal": plan.daily_goal, "today_done": done,
        "goal_met": done >= plan.daily_goal,
        "created_at": plan.created_at,
    }


@router.get("")
def list_plans(user: User = Depends(get_current_user),
               session: Session = Depends(get_session)) -> list[dict]:
    stmt = select(Plan).where(Plan.owner_id == user.id).order_by(Plan.id)
    return [_plan_dict(session, user, p) for p in session.exec(stmt).all()]


@router.post("", status_code=201)
def create_plan(payload: PlanCreate, user: User = Depends(get_current_user),
                session: Session = Depends(get_session)) -> dict:
    scope = _scope_from_payload(session, user, payload)
    plan = Plan(
        owner_id=user.id, name=payload.name, scope_type=scope.type,
        bank_id=scope.bank_ids[0] if scope.type == "bank" else None,
        bank_ids=json.dumps(scope.bank_ids),
        category_ids=json.dumps(scope.category_ids), tags=json.dumps(scope.tags),
        daily_goal=payload.daily_goal,
    )
    session.add(plan)
    session.commit()
    session.refresh(plan)
    return _plan_dict(session, user, plan)


@router.patch("/{plan_id}")
def update_plan(plan_id: int, payload: PlanCreate,
                user: User = Depends(get_current_user),
                session: Session = Depends(get_session)) -> dict:
    plan = session.get(Plan, plan_id)
    if plan is None or plan.owner_id != user.id:
        raise HTTPException(404, "plan not found")
    scope = _scope_from_payload(session, user, payload)
    plan.name = payload.name
    plan.scope_type = scope.type
    plan.bank_id = scope.bank_ids[0] if scope.type == "bank" else None
    plan.bank_ids = json.dumps(scope.bank_ids)
    plan.category_ids = json.dumps(scope.category_ids)
    plan.tags = json.dumps(scope.tags)
    plan.daily_goal = payload.daily_goal
    session.add(plan)
    session.commit()
    return _plan_dict(session, user, plan)


@router.delete("/{plan_id}")
def delete_plan(plan_id: int, user: User = Depends(get_current_user),
                session: Session = Depends(get_session)) -> dict:
    plan = session.get(Plan, plan_id)
    if plan is None or plan.owner_id != user.id:
        raise HTTPException(404, "plan not found")
    session.delete(plan)
    session.commit()
    return {"deleted": plan_id}
