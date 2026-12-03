"""agent_runtime.tools / approvals / artifacts / steps：工具权限在服务端，模型输出不能扩大权限（D4、§5）。

R0 直接执行；R1 由本次请求触发即可执行；R2 只生成审批卡片，批准后才在 worker 里应用；R3 不注册。
"""

import hashlib
import json
from datetime import timedelta
from pathlib import Path

import pytest
from sqlmodel import Session, create_engine, select

import mtt.db
from mtt.agent_runtime import approvals, artifacts, policy, steps, tools
from mtt.agent_runtime.approvals import ApprovalError
from mtt.agent_runtime.models import AgentApproval, AgentArtifact, AgentRun
from mtt.agent_runtime.service import AgentRuntimeError
from mtt.agent_runtime.policy import execute_tool
from mtt.agent_runtime.tools import ToolError, build_args, tool_schemas
from mtt.config import settings
from mtt.corpus.maintenance import create_bank, edit_question
from mtt.corpus.models import Question
from mtt.corpus.schemas import QuestionUpdate
from mtt.identity.service import create_user
from mtt.timeutil import utcnow


@pytest.fixture
def db(tmp_path: Path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'tools.db'}")
    monkeypatch.setattr(mtt.db, "engine", engine)
    monkeypatch.setattr(settings, "data_dir", str(tmp_path / "data"))
    mtt.db.run_migrations()
    with Session(engine) as session:
        alice, _ = create_user(session, "alice", password="local-test-password")
        bob, _ = create_user(session, "bob", password="local-test-password")
        ids = (alice.id, bob.id)
    from mtt.agent_runtime import service
    with Session(engine) as session:
        session_id = service.create_session(session, ids[0]).id
        run_id = service.post_message(session, ids[0], session_id, client_message_id="seed",
                                      parts=[{"type": "text", "text": "seed"}])[1].id
    return engine, *ids, run_id


def seeded(engine, alice, run_id, **overrides) -> tuple[int, dict]:
    with Session(engine) as session:
        bank_id = create_bank(session, alice, "Python 基础")["id"]
        args = build_args("questions_create", {"bank_id": bank_id, "stem": "表达式 2 ** 3 的结果是什么？",
                                               "answer": "8", "options": ["6", "8"], "source": "教程"})
        outcome = execute_tool(session, owner_id=alice, run_id=run_id, name="questions_create", args=args)
        assert outcome.ok, outcome.error
    return bank_id, outcome.result


# ---------- 注册表与参数 ----------

def test_registry_exposes_strict_schemas_and_no_destructive_tools():
    names = set(tools.REGISTRY)
    assert {"banks_list", "banks_create", "banks_rename", "banks_export", "questions_search", "questions_get",
            "questions_create", "questions_update", "questions_set_status", "categories_tree",
            "categories_create", "transfer_import_preview", "transfer_import_apply"} <= names
    assert not [n for n in names if "delete" in n or "remove" in n or "user" in n or "token" in n], "R3 永不注册"

    schemas = tool_schemas()
    assert {s["function"]["name"] for s in schemas} == names
    for schema in schemas:
        assert schema["type"] == "function" and schema["function"]["description"]
        assert schema["function"]["parameters"]["additionalProperties"] is False

    with pytest.raises(ToolError) as unknown_field:
        build_args("questions_get", {"question_id": 1, "owner_id": 2})
    assert unknown_field.value.code == "invalid_arguments"
    with pytest.raises(ToolError) as not_strict:
        build_args("questions_get", {"question_id": "1"})
    assert not_strict.value.code == "invalid_arguments"
    with pytest.raises(ToolError) as unknown_tool:
        build_args("questions_delete_all", {})
    assert unknown_tool.value.code == "unknown_tool"


def test_questions_create_ignores_owner_and_status_and_always_drafts_pending(db):
    engine, alice, bob, run_id = db
    with Session(engine) as session:
        create_bank(session, bob, "Bob 的题库")
        with pytest.raises(ToolError):
            build_args("questions_create", {"stem": "x", "answer": "y", "status": "active"})
        with pytest.raises(ToolError):
            build_args("questions_create", {"stem": "x", "answer": "y", "owner_id": bob})
    _, created = seeded(engine, alice, run_id)
    assert created["status"] == "pending" and "owner_id" not in created
    with Session(engine) as session:
        question = session.get(Question, created["id"])
        assert question.owner_id == alice and question.status == "pending"


# ---------- 风险分级 ----------

def test_risk_classification_follows_design_5_2(db):
    engine, alice, _, run_id = db
    bank_id, question = seeded(engine, alice, run_id)
    with Session(engine) as session:
        assert policy.classify(session, alice, "banks_list", build_args("banks_list", {})) == "R0"
        assert policy.classify(session, alice, "questions_search", build_args("questions_search", {"q": "x"})) == "R0"
        assert policy.classify(session, alice, "banks_export", build_args("banks_export", {"bank_id": bank_id})) == "R0"
        assert policy.classify(session, alice, "questions_create", build_args(
            "questions_create", {"stem": "a", "answer": "b"})) == "R1"
        assert policy.classify(session, alice, "questions_update", build_args(
            "questions_update", {"question_id": question["id"], "explanation": "x"})) == "R1", "改 pending 草稿是可逆的"
        assert policy.classify(session, alice, "questions_set_status", build_args(
            "questions_set_status", {"question_ids": [question["id"]], "status": "suspended"})) == "R1"
        assert policy.classify(session, alice, "questions_set_status", build_args(
            "questions_set_status", {"question_ids": [question["id"]], "status": "active"})) == "R2", "确认 active 是正式写入"
        assert policy.classify(session, alice, "transfer_import_apply", build_args(
            "transfer_import_apply", {"artifact_id": 1, "bank_id": bank_id})) == "R2"
        assert policy.classify(session, alice, "transfer_import_preview", build_args(
            "transfer_import_preview", {"artifact_id": 1, "bank_id": bank_id})) == "R0"

        activate = execute_tool(session, owner_id=alice, run_id=run_id, name="questions_set_status",
                                args=build_args("questions_set_status", {"question_ids": [question["id"]], "status": "active"}))
        decided, _ = approvals.decide(session, alice, activate.approval.id, "approve")
        approvals.apply_approval(session, alice, decided)
        session.expire_all()
        assert policy.classify(session, alice, "questions_update", build_args(
            "questions_update", {"question_id": question["id"], "explanation": "x"})) == "R2", "改复习中的题要审批"
        assert policy.classify(session, alice, "questions_set_status", build_args(
            "questions_set_status", {"question_ids": [question["id"]], "status": "suspended"})) == "R2"


# ---------- 执行：R0/R1 ----------

def test_read_and_draft_tools_are_owner_scoped_and_map_domain_errors(db):
    engine, alice, bob, run_id = db
    seeded(engine, alice, run_id)
    with Session(engine) as session:
        found = execute_tool(session, owner_id=alice, run_id=run_id, name="questions_search",
                             args=build_args("questions_search", {"q": "表达式"}))
        assert found.ok and found.result["total"] == 1 and found.risk == "R0"
        assert execute_tool(session, owner_id=bob, run_id=run_id, name="questions_search",
                            args=build_args("questions_search", {})).result["total"] == 0

        denied = execute_tool(session, owner_id=bob, run_id=run_id, name="questions_get",
                              args=build_args("questions_get", {"question_id": found.result["items"][0]["id"]}))
        assert denied.ok is False and denied.error["code"] == "question_not_found"

        invalid = execute_tool(session, owner_id=alice, run_id=run_id, name="questions_create",
                               args=build_args("questions_create", {"stem": "x", "answer": "y", "bank_id": 9999}))
        assert invalid.ok is False and invalid.error["code"] == "bank_not_found"
        assert isinstance(invalid.error["message"], str)


def test_banks_export_creates_artifact_and_reports_download(db):
    engine, alice, _, run_id = db
    bank_id, _ = seeded(engine, alice, run_id)
    with Session(engine) as session:
        exported = execute_tool(session, owner_id=alice, run_id=run_id, name="banks_export",
                                args=build_args("banks_export", {"bank_id": bank_id}))
        assert exported.ok and exported.artifact_ids
        result = exported.result
        assert result["download_url"].endswith(f"/artifacts/{exported.artifact_ids[0]}") and result["bytes"] > 0
        artifact = session.get(AgentArtifact, exported.artifact_ids[0])
        assert artifact.owner_id == alice and artifact.type == "bank_export" and artifact.sha256 == hashlib.sha256(
            artifacts.read_bytes(artifact)).hexdigest()


# ---------- R2：审批卡片、决策、应用 ----------

def test_r2_tool_only_creates_approval_card_until_applied(db):
    engine, alice, bob, run_id = db
    bank_id, question = seeded(engine, alice, run_id)
    args = build_args("questions_set_status", {"question_ids": [question["id"]], "status": "active"})
    with Session(engine) as session:
        outcome = execute_tool(session, owner_id=alice, run_id=run_id, name="questions_set_status", args=args)
        approval = outcome.approval
        assert outcome.ok and outcome.risk == "R2" and approval is not None
        assert outcome.result["approval_required"] is True and outcome.result["approval_id"] == approval.id
        payload = json.loads(approval.payload)
        assert payload["preview"]["changes"][0]["before"]["status"] == "pending"
        assert payload["preview"]["changes"][0]["after"]["status"] == "active"
        assert payload["preview"]["count"] == 1 and payload["source"]["run_id"] == run_id
        assert approval.payload_hash == policy.payload_hash("questions_set_status", args.model_dump())
        assert approval.expires_at is not None and approval.risk == "R2"
    from mtt.corpus.models import Question
    with Session(engine) as session:
        assert session.get(Question, question["id"]).status == "pending", "批准前不得写入"

    with Session(engine) as session:
        with pytest.raises(ApprovalError) as foreign:
            approvals.decide(session, bob, approval.id, "approve")
        assert foreign.value.code == "not_found"

    with Session(engine) as session:
        decided, run = approvals.decide(session, alice, approval.id, "approve")
        assert decided.status == "approved" and run.status == "queued", "run 不在 waiting_approval 时不动它"
        with pytest.raises(ApprovalError) as again:
            approvals.decide(session, alice, approval.id, "approve")
        assert again.value.code == "approval_not_pending"

    with Session(engine) as session:
        applied = approvals.apply_approval(session, alice, decided)
        assert applied.status == "applied" and applied.result["confirmed"] == [question["id"]]
        assert session.get(Question, question["id"]).status == "active"
        assert session.get(AgentApproval, approval.id).status == "applied"
        twice = approvals.apply_approval(session, alice, session.get(AgentApproval, approval.id))
        assert twice.status == "applied" and twice.result.get("already_applied") is True


def test_stale_or_expired_approvals_cannot_be_applied(db):
    engine, alice, _, run_id = db
    bank_id, question = seeded(engine, alice, run_id)
    with Session(engine) as session:
        first = execute_tool(session, owner_id=alice, run_id=run_id, name="questions_set_status",
                             args=build_args("questions_set_status", {"question_ids": [question["id"]], "status": "active"})).approval.id
        second = execute_tool(session, owner_id=alice, run_id=run_id, name="questions_set_status",
                              args=build_args("questions_set_status", {"question_ids": [question["id"]], "status": "active"})).approval.id

    # 预览后题目被改了：资源快照变化 → 批准时判定过期，不写入
    with Session(engine) as session:
        edit_question(session, alice, question["id"], QuestionUpdate(explanation="预览之后的修改"))
        decided, _ = approvals.decide(session, alice, first, "approve")
        assert decided.status == "expired" and decided.decided_at is not None
    with Session(engine) as session:
        with pytest.raises(ApprovalError) as cannot_apply:
            approvals.apply_approval(session, alice, decided)
        assert cannot_apply.value.code == "approval_not_approved"
        assert session.get(Question, question["id"]).status == "pending"

    # TTL 过期
    with Session(engine) as session:
        stale = session.get(AgentApproval, second)
        stale.expires_at = utcnow() - timedelta(seconds=1)
        session.add(stale)
        session.commit()
        rejected, _ = approvals.decide(session, alice, second, "reject")
        assert rejected.status == "rejected"


def test_decide_moves_waiting_run_back_to_queue(db):
    engine, alice, _, run_id = db
    bank_id, question = seeded(engine, alice, run_id)
    with Session(engine) as session:
        from mtt.agent_runtime import runs
        run = session.get(AgentRun, run_id)
        runs.transition(session, run, "running")
        runs.transition(session, run, "waiting_approval")
        approval = execute_tool(session, owner_id=alice, run_id=run.id, name="questions_set_status",
                                args=build_args("questions_set_status", {"question_ids": [question["id"]], "status": "active"})).approval
        run_id, approval_id = run.id, approval.id

    with Session(engine) as session:
        _, run = approvals.decide(session, alice, approval_id, "approve")
        assert run.id == run_id and run.status == "queued", "批准后重新入队，由任意 worker 领取应用"
    assert load_status(engine, run_id) == "queued"


def load_status(engine, run_id) -> str:
    with Session(engine) as session:
        return session.get(AgentRun, run_id).status


# ---------- 步骤审计 ----------

def test_record_step_increments_seq_and_keeps_audit(db):
    engine, alice, _, run_id = db
    with Session(engine) as session:
        run = session.get(AgentRun, run_id)
        first = steps.record_step(session, run, type="model", tool="generate", status="succeeded", duration_ms=12)
        second = steps.record_step(session, run, type="tool", tool="banks_list", args_summary={"a": 1},
                                   status="failed", error="boom")
        assert (first.seq, second.seq) == (1, 2) and run.step_count == 2
        assert second.error == "boom" and json.loads(second.args_summary) == {"a": 1}
        with pytest.raises(AgentRuntimeError):
            steps.record_step(session, run, type="tool", tool="x", status="succeeded", seq=2)


# ---------- artifact ----------

def test_artifact_storage_is_owner_isolated_and_verifies_hash(db):
    engine, alice, bob, run_id = db
    with Session(engine) as session:
        artifact = artifacts.store(session, alice, type="bank_import", filename="../../etc/passwd.json",
                                   content=b'{"format":"moneytotip-bank","version":1,"questions":[]}', mime="application/json")
        path = artifacts.path_for(artifact)
        assert ".." not in path.parts and path.exists() and path.name == "passwd.json"
        assert f"artifacts/{alice}/{artifact.id}/" in artifact.storage_key
        assert artifacts.read_bytes(artifact).startswith(b"{")
        with pytest.raises(artifacts.ArtifactError) as foreign:
            artifacts.get_artifact(session, bob, artifact.id)
        assert foreign.value.code == "not_found"
        path.write_bytes(b"tampered")
        with pytest.raises(artifacts.ArtifactError) as tampered:
            artifacts.read_bytes(artifact)
        assert tampered.value.code == "artifact_corrupted"


# ---------- 导入预览 / 应用 ----------

def test_import_preview_is_dry_run_and_apply_matches_it(db):
    engine, alice, _, run_id = db
    bank_id, existing = seeded(engine, alice, run_id)
    document = {"format": "moneytotip-bank", "version": 1, "questions": [
        {"stem": "列表是否可变？", "answer": "对", "qtype": "judge", "source": "教程", "status": "active"},
        {"stem": existing["stem"], "answer": existing["answer"]},
        {"stem": "", "answer": "缺题面"},
    ]}
    with Session(engine) as session:
        artifact = artifacts.store(session, alice, type="bank_import", filename="import.json",
                                   content=json.dumps(document, ensure_ascii=False).encode("utf-8"),
                                   mime="application/json")
        preview = execute_tool(session, owner_id=alice, run_id=run_id, name="transfer_import_preview",
                               args=build_args("transfer_import_preview", {"artifact_id": artifact.id, "bank_id": bank_id}))
        assert preview.ok and preview.risk == "R0"
        report = preview.result["report"]
        assert report["to_create"] == 1 and report["duplicates"] == 1 and len(report["invalid"]) == 1
        assert len(session.exec(select(Question)).all()) == 1, "预览不写库"

        apply = execute_tool(session, owner_id=alice, run_id=run_id, name="transfer_import_apply",
                             args=build_args("transfer_import_apply", {"artifact_id": artifact.id, "bank_id": bank_id}))
        assert apply.risk == "R2" and apply.approval is not None
        decided, _ = approvals.decide(session, alice, apply.approval.id, "approve")
        applied = approvals.apply_approval(session, alice, decided)
        assert applied.result["created"] == 1 and applied.result["duplicates"] == 1
        assert len(session.exec(select(Question)).all()) == 2
        with pytest.raises(ToolError):
            build_args("transfer_import_apply", {"artifact_id": artifact.id, "bank_id": bank_id, "path": "/etc/passwd"})
