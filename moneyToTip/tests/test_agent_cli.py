import json
from pathlib import Path

import pytest
from sqlmodel import Session, create_engine
from typer.testing import CliRunner

import mtt.agent
import mtt.db
from mtt.cli import app
from mtt.identity.service import create_user


@pytest.fixture
def agent_db(tmp_path: Path, monkeypatch):
    test_engine = create_engine(f"sqlite:///{tmp_path / 'agent.db'}")
    monkeypatch.setattr(mtt.db, "engine", test_engine)
    monkeypatch.setattr(mtt.agent, "engine", test_engine)
    mtt.db.run_migrations()
    with Session(test_engine) as session:
        create_user(session, "agent", password="local-test-password")
        create_user(session, "other", password="local-test-password")
    return test_engine


runner = CliRunner()


def invoke(*args, input_text: str | None = None, owner: str = "agent"):
    return runner.invoke(app, ["agent", "--owner", owner, *map(str, args)], input=input_text)


def success(result) -> dict:
    assert result.exit_code == 0, f"{result.output}\n{result.exception!r}"
    return json.loads(result.stdout)


def failure(result) -> dict:
    assert result.exit_code == 2, f"{result.output}\n{result.exception!r}"
    return json.loads(result.stderr)


def make_bank() -> int:
    return success(invoke("bank-create", "Python 基础", "--description", "Agent 维护"))["result"]["id"]


def make_question(bank_id: int, **overrides) -> dict:
    payload = {
        "stem": "表达式 2 ** 3 的结果是什么？",
        "answer": "8",
        "qtype": "choice",
        "options": ["6", "8"],
        "source": "Python 教程",
        "bank_id": bank_id,
        "tags": ["Python"],
    }
    payload.update(overrides)
    return success(invoke("create", "--input", "-", input_text=json.dumps(payload)))["result"]


def test_agent_question_lifecycle_and_duplicate_guard(agent_db):
    bank_id = make_bank()
    question = make_question(bank_id)
    assert question["status"] == "pending"

    duplicate = failure(invoke("create", "--input", "-", input_text=json.dumps({
        "stem": question["stem"], "answer": question["answer"], "bank_id": bank_id,
    })))
    assert duplicate["error"]["code"] == "duplicate_question"

    found = success(invoke("search", "--q", "表达式", "--bank-id", bank_id, "--status", "pending"))
    assert found["result"]["total"] == 1
    assert found["result"]["items"][0]["id"] == question["id"]

    updated = success(invoke("update", question["id"], "--input", "-",
                             input_text=json.dumps({"explanation": "幂运算", "difficulty": 2})))
    assert updated["result"]["explanation"] == "幂运算"
    assert updated["result"]["difficulty"] == 2

    activated = success(invoke("set-status", question["id"], "active"))
    assert activated["result"]["status"] == "active"
    assert success(invoke("get", question["id"]))["result"]["status"] == "active"


def test_agent_rejects_invalid_activation_without_persisting_question(agent_db):
    bank_id = make_bank()
    invalid = failure(invoke("create", "--input", "-", input_text=json.dumps({
        "stem": "无效选择题", "answer": "不在选项里", "qtype": "choice",
        "options": ["甲", "乙"], "source": "测试", "bank_id": bank_id, "status": "active",
    })))
    assert invalid["error"]["code"] == "invalid_question"
    assert success(invoke("search", "--bank-id", bank_id))["result"]["total"] == 0

    pending = make_question(bank_id, source="")
    rejected = failure(invoke("set-status", pending["id"], "active"))
    assert "来源说明不能为空" in rejected["error"]["message"]
    assert success(invoke("get", pending["id"]))["result"]["status"] == "pending"
    assert success(invoke("set-status", pending["id"], "suspended"))["result"]["status"] == "suspended"

    unknown = failure(invoke("update", pending["id"], "--input", "-", input_text='{"typo": 1}'))
    assert unknown["error"]["code"] == "invalid_input"


def test_agent_enforces_owner_isolation(agent_db):
    question_id = make_question(make_bank())["id"]
    result = failure(invoke("get", question_id, owner="other"))
    assert result["error"]["code"] == "question_not_found"
    assert success(invoke("search", owner="other"))["result"]["total"] == 0


def test_agent_import_export_roundtrip_and_csv(agent_db, tmp_path: Path):
    bank_id = make_bank()
    document = {
        "format": "moneytotip-bank", "version": 1,
        "bank": {"name": "Python 基础"},
        "questions": [
            {"stem": "列表是否可变？", "answer": "对", "qtype": "judge", "source": "教程", "status": "active"},
            {"stem": "len('abc') 等于多少？", "answer": "3", "qtype": "blank", "source": "教程", "status": "pending"},
            {"stem": "列表是否可变？", "answer": "对", "qtype": "judge", "source": "教程", "status": "active"},
        ],
    }
    source = tmp_path / "import.json"
    source.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    report = success(invoke("import", bank_id, "--input", source))["result"]
    assert report["created"] == 2
    assert report["duplicates"] == 1
    assert report["invalid"] == []

    exported = success_raw(invoke("export", bank_id, "--format", "json"))
    assert exported["format"] == "moneytotip-bank"
    assert len(exported["questions"]) == 2

    roundtrip = tmp_path / "roundtrip.json"
    roundtrip.write_text(json.dumps(exported, ensure_ascii=False), encoding="utf-8")
    second_bank = success(invoke("bank-create", "第二个题库"))["result"]["id"]
    imported = success(invoke("import", second_bank, "--input", roundtrip))["result"]
    assert imported["created"] == 2 and imported["duplicates"] == 0

    csv_path = tmp_path / "questions.csv"
    metadata = success(invoke("export", bank_id, "--format", "csv", "--output", csv_path))
    assert metadata["result"]["format"] == "csv"
    content = csv_path.read_bytes()
    assert content.startswith(b"\xef\xbb\xbf") and "列表是否可变？".encode() in content


def success_raw(result) -> dict:
    assert result.exit_code == 0, f"{result.output}\n{result.exception!r}"
    return json.loads(result.stdout)
