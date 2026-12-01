"""面向 AI Agent 的 JSON 题库维护命令；不直接暴露凭证或 SQL。"""

import json
import sys
from pathlib import Path

import typer
from pydantic import BaseModel, ValidationError
from sqlmodel import Session, func, or_, select

from mtt.corpus import transfer
from mtt.corpus.models import Category, Question, QuestionBank
from mtt.corpus.schemas import VALID_QTYPES, QuestionCreate, QuestionUpdate
from mtt.corpus.service import (
    create_question,
    ensure_default_bank,
    resolve_category_path,
    to_dict,
)
from mtt.corpus.validation import validate_question
from mtt.db import engine
from mtt.identity.models import User

app = typer.Typer(
    name="agent",
    help="AI Agent 题库维护：结构化 JSON、账号隔离、安全状态操作。",
    no_args_is_help=True,
)
STATUSES = {"pending", "active", "flagged", "suspended"}


@app.callback()
def agent_options(
    ctx: typer.Context,
    owner: str | None = typer.Option(None, "--owner", envvar="MTT_OWNER", help="目标账号；也可用 MTT_OWNER。"),
) -> None:
    ctx.obj = owner


def _abort(code: str, message: str) -> None:
    typer.echo(json.dumps({"ok": False, "error": {"code": code, "message": message}},
                          ensure_ascii=False), err=True)
    raise typer.Exit(2)


def _user(session: Session, username: str | None) -> User:
    if username:
        user = session.exec(select(User).where(User.username == username)).first()
    else:
        user = session.exec(select(User).where(User.role == "admin").order_by(User.id)).first()
    if user is None:
        _abort("owner_not_found", f"账号不存在：{username or '未找到管理员'}")
    return user


def _emit(user: User, result: object) -> None:
    typer.echo(json.dumps({
        "ok": True,
        "owner": {"id": user.id, "username": user.username},
        "result": result,
    }, ensure_ascii=False, indent=2))


def _question_dict(question: Question) -> dict:
    return {**to_dict(question), "created_at": question.created_at.isoformat()}


def _owned_question(session: Session, user: User, question_id: int) -> Question:
    question = session.get(Question, question_id)
    if question is None or question.owner_id != user.id:
        _abort("question_not_found", f"题目不存在或不属于当前账号：{question_id}")
    return question


def _owned_bank(session: Session, user: User, bank_id: int) -> QuestionBank:
    bank = transfer.owned_bank(session, user.id, bank_id)
    if bank is None:
        _abort("bank_not_found", f"题库不存在或不属于当前账号：{bank_id}")
    return bank


def _check_category(session: Session, user: User, category_id: int | None) -> None:
    if category_id is None:
        return
    category = session.get(Category, category_id)
    if category is None or category.owner_id != user.id:
        _abort("category_not_found", f"分类不存在或不属于当前账号：{category_id}")


def _read_model(source: str, model: type[BaseModel]) -> BaseModel:
    try:
        text = sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
        raw = json.loads(text)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        _abort("invalid_input", f"无法读取 JSON：{exc}")
    if not isinstance(raw, dict):
        _abort("invalid_input", "JSON 顶层必须是对象")
    unknown = sorted(set(raw) - set(model.model_fields))
    if unknown:
        _abort("invalid_input", f"包含未知字段：{', '.join(unknown)}")
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        details = "; ".join(f"{'.'.join(map(str, item['loc']))}: {item['msg']}" for item in exc.errors())
        _abort("invalid_input", details)


@app.command("banks")
def banks(ctx: typer.Context) -> None:
    """列出当前账号的题库与复习中题目数。"""
    with Session(engine) as session:
        user = _user(session, ctx.obj)
        rows = session.exec(select(QuestionBank).where(QuestionBank.owner_id == user.id).order_by(QuestionBank.id)).all()
        if not any(row.is_default for row in rows):
            rows.append(ensure_default_bank(session, user.id))
        counts = dict(session.exec(
            select(Question.bank_id, func.count())
            .where(Question.owner_id == user.id, Question.status == "active")
            .group_by(Question.bank_id)
        ).all())
        _emit(user, [{"id": row.id, "name": row.name, "description": row.description,
                      "is_default": row.is_default, "question_count": counts.get(row.id, 0)}
                     for row in rows])


@app.command("bank-create")
def bank_create(ctx: typer.Context, name: str, description: str = "") -> None:
    """创建题库；同名题库明确失败，避免重复创建。"""
    if not name.strip():
        _abort("invalid_bank", "题库名称不能为空")
    with Session(engine) as session:
        user = _user(session, ctx.obj)
        existing = session.exec(select(QuestionBank).where(
            QuestionBank.owner_id == user.id, QuestionBank.name == name.strip())).first()
        if existing:
            _abort("duplicate_bank", f"同名题库已存在：{existing.id}")
        bank = QuestionBank(owner_id=user.id, name=name.strip(), description=description)
        session.add(bank)
        session.commit()
        session.refresh(bank)
        _emit(user, {"id": bank.id, "name": bank.name, "description": bank.description})


@app.command("search")
def search(
    ctx: typer.Context,
    q: str = "",
    bank_id: int | None = None,
    status: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> None:
    """按关键词、题库和状态检索题目，结果按最近创建排序。"""
    if not 1 <= limit <= 100 or offset < 0:
        _abort("invalid_pagination", "limit 必须为 1..100，offset 不能小于 0")
    if status is not None and status not in STATUSES:
        _abort("invalid_status", f"status 必须是：{', '.join(sorted(STATUSES))}")
    with Session(engine) as session:
        user = _user(session, ctx.obj)
        filters = [Question.owner_id == user.id]
        if q.strip():
            keyword = q.strip()
            filters.append(or_(Question.stem.contains(keyword), Question.answer.contains(keyword),
                               Question.source.contains(keyword), Question.tags.contains(keyword)))
        if bank_id is not None:
            _owned_bank(session, user, bank_id)
            filters.append(Question.bank_id == bank_id)
        if status is not None:
            filters.append(Question.status == status)
        total = session.exec(select(func.count()).select_from(Question).where(*filters)).one()
        rows = session.exec(select(Question).where(*filters)
                            .order_by(Question.id.desc()).limit(limit).offset(offset)).all()
        _emit(user, {"items": [_question_dict(row) for row in rows],
                     "total": total, "limit": limit, "offset": offset})


@app.command("get")
def get(ctx: typer.Context, question_id: int) -> None:
    """读取当前账号的一道题。"""
    with Session(engine) as session:
        user = _user(session, ctx.obj)
        _emit(user, _question_dict(_owned_question(session, user, question_id)))


@app.command("create")
def create(ctx: typer.Context, input: str = typer.Option(..., "--input", help="JSON 文件，或 - 表示 stdin。")) -> None:
    """新增题目，默认 pending；同题库同题面答案返回查重错误。"""
    payload = _read_model(input, QuestionCreate)
    assert isinstance(payload, QuestionCreate)
    if payload.qtype not in VALID_QTYPES:
        _abort("invalid_qtype", f"qtype 必须是：{', '.join(sorted(VALID_QTYPES))}")
    if payload.status not in STATUSES:
        _abort("invalid_status", f"status 必须是：{', '.join(sorted(STATUSES))}")
    with Session(engine) as session:
        user = _user(session, ctx.obj)
        if payload.bank_id is not None:
            _owned_bank(session, user, payload.bank_id)
        bank_id = payload.bank_id or ensure_default_bank(session, user.id).id
        _check_category(session, user, payload.category_id)
        duplicate = session.exec(select(Question).where(
            Question.owner_id == user.id, Question.bank_id == bank_id,
            Question.stem == payload.stem, Question.answer == payload.answer)).first()
        if duplicate:
            _abort("duplicate_question", f"相同题面和答案已存在：{duplicate.id}")
        if payload.status == "active":
            candidate = Question(
                owner_id=user.id, stem=payload.stem, answer=payload.answer,
                qtype=payload.qtype, options=json.dumps(payload.options, ensure_ascii=False),
                source=payload.source,
            )
            errors = validate_question(candidate)
            if errors:
                _abort("invalid_question", "；".join(errors))
        question = create_question(
            session, owner_id=user.id, stem=payload.stem, answer=payload.answer,
            qtype=payload.qtype, options=payload.options, explanation=payload.explanation,
            source=payload.source, tags=payload.tags, difficulty=payload.difficulty,
            category_id=payload.category_id, bank_id=bank_id, status=payload.status,
        )
        _emit(user, _question_dict(question))


@app.command("update")
def update(ctx: typer.Context, question_id: int,
           input: str = typer.Option(..., "--input", help="部分字段 JSON 文件，或 - 表示 stdin。")) -> None:
    """部分更新题目；不允许用空 JSON 或未知字段静默成功。"""
    payload = _read_model(input, QuestionUpdate)
    assert isinstance(payload, QuestionUpdate)
    values = payload.model_dump(exclude_unset=True)
    if not values:
        _abort("invalid_input", "至少提供一个需要修改的字段")
    if payload.qtype is not None and payload.qtype not in VALID_QTYPES:
        _abort("invalid_qtype", f"qtype 必须是：{', '.join(sorted(VALID_QTYPES))}")
    with Session(engine) as session:
        user = _user(session, ctx.obj)
        question = _owned_question(session, user, question_id)
        if "bank_id" in values and values["bank_id"] is not None:
            _owned_bank(session, user, values["bank_id"])
        _check_category(session, user, values.get("category_id"))
        for field, value in values.items():
            if field in ("options", "tags") and value is not None:
                value = json.dumps(value, ensure_ascii=False)
            setattr(question, field, value)
        content_fields = {"stem", "answer", "qtype", "options", "source"}
        errors = validate_question(question)
        if errors and content_fields & values.keys():
            session.rollback()
            _abort("invalid_question", "；".join(errors))
        session.add(question)
        session.commit()
        session.refresh(question)
        _emit(user, _question_dict(question))


@app.command("set-status")
def set_status(ctx: typer.Context, question_id: int, status: str) -> None:
    """维护 pending/active/flagged/suspended；active 前必须通过完整性校验。"""
    if status not in STATUSES:
        _abort("invalid_status", f"status 必须是：{', '.join(sorted(STATUSES))}")
    with Session(engine) as session:
        user = _user(session, ctx.obj)
        question = _owned_question(session, user, question_id)
        if status == "active":
            errors = validate_question(question)
            if errors:
                _abort("invalid_question", "；".join(errors))
        question.status = status
        session.add(question)
        session.commit()
        _emit(user, {"id": question.id, "status": question.status})


@app.command("import")
def import_bank(ctx: typer.Context, bank_id: int,
                input: str = typer.Option(..., "--input", help="JSON/CSV/TSV/TXT 文件。")) -> None:
    """事务化导入题库，返回完整的新增、去重与待修正报告。"""
    path = Path(input)
    try:
        content = path.read_bytes()
    except OSError as exc:
        _abort("invalid_input", f"无法读取导入文件：{exc}")
    with Session(engine) as session:
        user = _user(session, ctx.obj)
        bank = _owned_bank(session, user, bank_id)
        try:
            report = transfer.import_bank_file(session, user.id, bank, path.name, content)
        except ValueError as exc:
            _abort("invalid_import", str(exc))
        _emit(user, report)


@app.command("export")
def export_bank(ctx: typer.Context, bank_id: int,
                format: str = "json", output: str | None = None) -> None:
    """导出原始 JSON/CSV；不含学习记录。指定 output 时返回文件元数据。"""
    if format not in {"json", "csv"}:
        _abort("invalid_format", "format 只支持 json 或 csv")
    with Session(engine) as session:
        user = _user(session, ctx.obj)
        bank = _owned_bank(session, user, bank_id)
        if format == "json":
            payload = json.dumps(transfer.export_bank_json(session, user.id, bank),
                                 ensure_ascii=False, indent=2).encode("utf-8")
        else:
            payload = transfer.export_bank_csv(session, user.id, bank).encode("utf-8-sig")
    if output:
        path = Path(output)
        try:
            path.write_bytes(payload)
        except OSError as exc:
            _abort("output_error", f"无法写入导出文件：{exc}")
        typer.echo(json.dumps({"ok": True, "result": {"output": str(path), "format": format,
                                                       "bytes": len(payload)}}, ensure_ascii=False))
    else:
        sys.stdout.buffer.write(payload)
        sys.stdout.buffer.write(b"\n")
