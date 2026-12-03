"""面向 AI Agent 的 JSON 题库维护命令；不直接暴露凭证或 SQL。

领域逻辑与校验全部在 mtt.corpus.maintenance，这里只负责账号解析、JSON 输入和输出格式。
"""

import json
import sys
from pathlib import Path

import typer
from pydantic import BaseModel, ValidationError
from sqlmodel import Session, select

from mtt.corpus import maintenance
from mtt.corpus.maintenance import MaintenanceError
from mtt.corpus.schemas import QuestionCreate, QuestionUpdate
from mtt.db import engine
from mtt.identity.models import User

app = typer.Typer(
    name="agent",
    help="AI Agent 题库维护：结构化 JSON、账号隔离、安全状态操作。",
    no_args_is_help=True,
)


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


def _call(operation, *args, **kwargs):
    """执行领域操作，把稳定的 MaintenanceError.code 原样映射为 CLI 错误码。"""
    try:
        return operation(*args, **kwargs)
    except MaintenanceError as exc:
        _abort(exc.code, exc.message)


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
        _emit(user, _call(maintenance.list_banks, session, user.id))


@app.command("bank-create")
def bank_create(ctx: typer.Context, name: str, description: str = "") -> None:
    """创建题库；同名题库明确失败，避免重复创建。"""
    with Session(engine) as session:
        user = _user(session, ctx.obj)
        _emit(user, _call(maintenance.create_bank, session, user.id, name, description))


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
    with Session(engine) as session:
        user = _user(session, ctx.obj)
        _emit(user, _call(maintenance.search_questions, session, user.id, q=q, bank_id=bank_id,
                          status=status, limit=limit, offset=offset))


@app.command("get")
def get(ctx: typer.Context, question_id: int) -> None:
    """读取当前账号的一道题。"""
    with Session(engine) as session:
        user = _user(session, ctx.obj)
        _emit(user, _call(maintenance.get_question, session, user.id, question_id))


@app.command("create")
def create(ctx: typer.Context, input: str = typer.Option(..., "--input", help="JSON 文件，或 - 表示 stdin。")) -> None:
    """新增题目，默认 pending；同题库同题面答案返回查重错误。"""
    payload = _read_model(input, QuestionCreate)
    assert isinstance(payload, QuestionCreate)
    with Session(engine) as session:
        user = _user(session, ctx.obj)
        _emit(user, _call(maintenance.add_question, session, user.id, payload))


@app.command("update")
def update(ctx: typer.Context, question_id: int,
           input: str = typer.Option(..., "--input", help="部分字段 JSON 文件，或 - 表示 stdin。")) -> None:
    """部分更新题目；不允许用空 JSON 或未知字段静默成功。"""
    payload = _read_model(input, QuestionUpdate)
    assert isinstance(payload, QuestionUpdate)
    with Session(engine) as session:
        user = _user(session, ctx.obj)
        _emit(user, _call(maintenance.edit_question, session, user.id, question_id, payload))


@app.command("set-status")
def set_status(ctx: typer.Context, question_id: int, status: str) -> None:
    """维护 pending/active/flagged/suspended；active 前必须通过完整性校验。"""
    with Session(engine) as session:
        user = _user(session, ctx.obj)
        _emit(user, _call(maintenance.set_question_status, session, user.id, question_id, status))


@app.command("import")
def import_bank(ctx: typer.Context, bank_id: int,
                input: str = typer.Option(..., "--input", help="JSON/CSV/TSV/TXT 文件。")) -> None:
    """事务化导入题库，返回完整的新增、去重与待修正报告。"""
    try:
        content = Path(input).read_bytes()
    except OSError as exc:
        _abort("invalid_input", f"无法读取导入文件：{exc}")
    with Session(engine) as session:
        user = _user(session, ctx.obj)
        _emit(user, _call(maintenance.import_bank, session, user.id, bank_id, Path(input).name, content))


@app.command("export")
def export_bank(ctx: typer.Context, bank_id: int,
                format: str = "json", output: str | None = None) -> None:
    """导出原始 JSON/CSV；不含学习记录。指定 output 时返回文件元数据。"""
    with Session(engine) as session:
        user = _user(session, ctx.obj)
        payload = _call(maintenance.export_bank, session, user.id, bank_id, format)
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
