"""审批与产物 API（设计 §11）：列表、批准、拒绝、上传导入文件、下载导出产物。

审批 API 只改变审批状态并让 run 回队；真正的题库写入只发生在 worker（见 worker tools 测试）。
"""

import io
import json

import pytest
from sqlmodel import Session

from mtt.agent_runtime import policy, service
from mtt.agent_runtime.tools import build_args
from mtt.corpus.maintenance import add_question, create_bank
from mtt.corpus.models import Question
from mtt.corpus.schemas import QuestionCreate
from mtt.db import engine
from mtt.identity.service import create_user

BASE = "/api/v1/agent"


@pytest.fixture(scope="session")
def other_auth(client):
    with Session(engine) as session:
        _, token = create_user(session, "approval-other", password="local-test-password")
    return {"Authorization": f"Bearer {token}"}


def make_run_with_approval(client, auth, admin) -> tuple[int, int, int, int]:
    """走真实服务造一个 waiting_approval 的 run + 一张待审批卡片；返回 (session_id, run_id, approval_id, question_id)。"""
    import uuid
    owner_id, _ = admin
    with Session(engine) as session:
        bank_id = create_bank(session, owner_id, f"审批题库-{uuid.uuid4().hex[:6]}")["id"]
        question = add_question(session, owner_id, QuestionCreate(
            stem="HTTP 的默认端口是？", answer="80", qtype="blank", source="教程", bank_id=bank_id))
        session_id = service.create_session(session, owner_id).id
        run = service.post_message(session, owner_id, session_id, client_message_id=f"seed-{question['id']}",
                                   parts=[{"type": "text", "text": "确认这道题"}])[1]
        from mtt.agent_runtime import runs
        runs.transition(session, run, "running")
        outcome = policy.execute_tool(session, owner_id=owner_id, run_id=run.id, name="questions_set_status",
                                      args=build_args("questions_set_status",
                                                      {"question_ids": [question["id"]], "status": "active"}))
        runs.transition(session, run, "waiting_approval")
        return session_id, run.id, outcome.approval.id, question["id"]


def test_list_and_read_approvals_with_preview_and_hash(client, auth, admin):
    session_id, run_id, approval_id, question_id = make_run_with_approval(client, auth, admin)

    pending = client.get(f"{BASE}/approvals?status=pending", headers=auth)
    assert pending.status_code == 200
    card = next(item for item in pending.json() if item["id"] == approval_id)
    assert card["action"] == "questions_set_status" and card["risk"] == "R2" and card["run_id"] == run_id
    assert len(card["payload_hash"]) == 64 and card["expires_at"] is not None
    assert card["preview"]["changes"][0]["after"]["status"] == "active"
    assert card["args"] == {"question_ids": [question_id], "status": "active"}

    single = client.get(f"{BASE}/approvals/{approval_id}", headers=auth)
    assert single.status_code == 200 and single.json()["id"] == approval_id
    assert client.get(f"{BASE}/approvals?status=nonsense", headers=auth).status_code == 422


def test_approve_requeues_run_and_reject_cancels_it(client, auth, admin):
    _, run_id, approval_id, question_id = make_run_with_approval(client, auth, admin)
    approved = client.post(f"{BASE}/approvals/{approval_id}/approve", headers=auth)
    assert approved.status_code == 200
    assert approved.json()["approval"]["status"] == "approved"
    assert approved.json()["run"]["status"] == "queued", "批准后由 worker 领取应用，API 本身不写题"
    with Session(engine) as session:
        assert session.get(Question, question_id).status == "pending"

    again = client.post(f"{BASE}/approvals/{approval_id}/approve", headers=auth)
    assert again.status_code == 409, "重复批准被拒绝"

    _, second_run, second_approval, _ = make_run_with_approval(client, auth, admin)
    rejected = client.post(f"{BASE}/approvals/{second_approval}/reject", headers=auth)
    assert rejected.status_code == 200
    assert rejected.json()["approval"]["status"] == "rejected"
    assert rejected.json()["run"]["status"] == "queued"


def test_approvals_are_owner_scoped(client, auth, other_auth, admin):
    _, _, approval_id, _ = make_run_with_approval(client, auth, admin)
    assert client.get(f"{BASE}/approvals/{approval_id}", headers=other_auth).status_code == 404
    assert client.post(f"{BASE}/approvals/{approval_id}/approve", headers=other_auth).status_code == 404
    assert client.post(f"{BASE}/approvals/{approval_id}/reject", headers=other_auth).status_code == 404
    assert approval_id not in [a["id"] for a in client.get(f"{BASE}/approvals", headers=other_auth).json()]
    assert client.get(f"{BASE}/approvals").status_code == 401


def test_artifact_upload_list_and_download_roundtrip(client, auth, other_auth):
    document = {"format": "moneytotip-bank", "version": 1,
                "questions": [{"stem": "列表是否可变？", "answer": "对", "qtype": "judge", "source": "教程"}]}
    files = {"file": ("import.json", io.BytesIO(json.dumps(document, ensure_ascii=False).encode("utf-8")),
                      "application/json")}
    uploaded = client.post(f"{BASE}/artifacts", headers=auth, files=files)
    assert uploaded.status_code == 201, uploaded.text
    artifact_id = uploaded.json()["id"]
    assert uploaded.json()["type"] == "bank_import" and uploaded.json()["filename"] == "import.json"
    assert uploaded.json()["size"] > 0 and len(uploaded.json()["sha256"]) == 64

    listed = client.get(f"{BASE}/artifacts", headers=auth).json()
    assert artifact_id in [a["id"] for a in listed]

    downloaded = client.get(f"{BASE}/artifacts/{artifact_id}", headers=auth)
    assert downloaded.status_code == 200
    assert json.loads(downloaded.content.decode("utf-8"))["format"] == "moneytotip-bank"
    assert "import.json" in downloaded.headers["content-disposition"]

    assert client.get(f"{BASE}/artifacts/{artifact_id}", headers=other_auth).status_code == 404
    assert artifact_id not in [a["id"] for a in client.get(f"{BASE}/artifacts", headers=other_auth).json()]

    bad = client.post(f"{BASE}/artifacts", headers=auth,
                      files={"file": ("evil.sh", io.BytesIO(b"rm -rf /"), "text/x-sh")})
    assert bad.status_code == 422, "只允许导入文档扩展名"


def test_artifact_upload_rejects_oversize_and_empty_files(client, auth):
    empty = client.post(f"{BASE}/artifacts", headers=auth, files={"file": ("a.json", io.BytesIO(b""), "application/json")})
    assert empty.status_code == 422
    big = client.post(f"{BASE}/artifacts", headers=auth,
                      files={"file": ("big.json", io.BytesIO(b"x" * (5 * 1024 * 1024 + 1)), "application/json")})
    assert big.status_code == 422
