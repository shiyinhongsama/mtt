"""corpus.maintenance：CLI、Agent 工具与 Console 共用的题库领域操作。

直接以 Session 调用，验证 owner 隔离、稳定错误码与失败不落库；CLI 外壳见 test_agent_cli。
"""

import json
from pathlib import Path

import pytest
from sqlmodel import Session, create_engine, select

import mtt.db
from mtt.corpus import maintenance
from mtt.corpus.maintenance import MaintenanceError
from mtt.corpus.models import Question, QuestionBank
from mtt.corpus.schemas import QuestionCreate, QuestionUpdate
from mtt.identity.service import create_user


@pytest.fixture
def db(tmp_path: Path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'maintenance.db'}")
    monkeypatch.setattr(mtt.db, "engine", engine)
    mtt.db.run_migrations()
    with Session(engine) as session:
        alice, _ = create_user(session, "alice", password="local-test-password")
        bob, _ = create_user(session, "bob", password="local-test-password")
        ids = (alice.id, bob.id)
    return engine, *ids


def question_payload(bank_id: int, **overrides) -> QuestionCreate:
    data = {
        "stem": "表达式 2 ** 3 的结果是什么？", "answer": "8", "qtype": "choice",
        "options": ["6", "8"], "source": "Python 教程", "bank_id": bank_id, "tags": ["Python"],
    }
    data.update(overrides)
    return QuestionCreate(**data)


def seeded(db) -> tuple[int, dict]:
    engine, alice, _ = db
    with Session(engine) as session:
        bank_id = maintenance.create_bank(session, alice, "Python 基础")["id"]
        question = maintenance.add_question(session, alice, question_payload(bank_id))
    return bank_id, question


def test_create_bank_rejects_blank_and_duplicate_names(db):
    engine, alice, _ = db
    with Session(engine) as session:
        bank = maintenance.create_bank(session, alice, "Python 基础", "Agent 维护")
        assert bank["name"] == "Python 基础" and bank["description"] == "Agent 维护" and bank["id"] > 0

        with pytest.raises(MaintenanceError) as blank:
            maintenance.create_bank(session, alice, "   ")
        assert blank.value.code == "invalid_bank"

        with pytest.raises(MaintenanceError) as duplicate:
            maintenance.create_bank(session, alice, "Python 基础")
        assert duplicate.value.code == "duplicate_bank"
        assert duplicate.value.message.endswith(str(bank["id"]))
        assert len(session.exec(select(QuestionBank)).all()) == 1


def test_add_question_validates_before_persisting(db):
    engine, alice, bob = db
    with Session(engine) as session:
        bank_id = maintenance.create_bank(session, alice, "Python 基础")["id"]
        bob_bank = maintenance.create_bank(session, bob, "Bob 的题库")["id"]
        question = maintenance.add_question(session, alice, question_payload(bank_id))
        assert question["status"] == "pending" and question["created_at"]

        with pytest.raises(MaintenanceError) as duplicate:
            maintenance.add_question(session, alice, question_payload(
                bank_id, stem=question["stem"], answer=question["answer"]))
        assert duplicate.value.code == "duplicate_question"

        with pytest.raises(MaintenanceError) as invalid:
            maintenance.add_question(session, alice, question_payload(
                bank_id, stem="无效选择题", answer="不在选项里", status="active"))
        assert invalid.value.code == "invalid_question"

        with pytest.raises(MaintenanceError) as foreign_bank:
            maintenance.add_question(session, alice, question_payload(bob_bank))
        assert foreign_bank.value.code == "bank_not_found"

        with pytest.raises(MaintenanceError) as foreign_category:
            maintenance.add_question(session, alice, question_payload(bank_id, category_id=999))
        assert foreign_category.value.code == "category_not_found"

        with pytest.raises(MaintenanceError) as bad_type:
            maintenance.add_question(session, alice, question_payload(bank_id, qtype="essay"))
        assert bad_type.value.code == "invalid_qtype"

        assert [q.id for q in session.exec(select(Question)).all()] == [question["id"]]


def test_edit_question_rolls_back_invalid_content_but_allows_metadata_fixes(db):
    engine, alice, _ = db
    bank_id, question = seeded(db)
    with Session(engine) as session:
        with pytest.raises(MaintenanceError) as empty:
            maintenance.edit_question(session, alice, question["id"], QuestionUpdate())
        assert empty.value.code == "invalid_input"

        with pytest.raises(MaintenanceError) as broken:
            maintenance.edit_question(session, alice, question["id"],
                                      QuestionUpdate(answer="不在选项里"))
        assert broken.value.code == "invalid_question"
        assert maintenance.get_question(session, alice, question["id"])["answer"] == "8"

        fixed = maintenance.edit_question(session, alice, question["id"],
                                          QuestionUpdate(explanation="幂运算", difficulty=2))
        assert fixed["explanation"] == "幂运算" and fixed["difficulty"] == 2

        with pytest.raises(MaintenanceError) as bad_type:
            maintenance.edit_question(session, alice, question["id"], QuestionUpdate(qtype="essay"))
        assert bad_type.value.code == "invalid_qtype"


def test_set_status_requires_complete_question_only_for_active(db):
    engine, alice, _ = db
    bank_id, _ = seeded(db)
    with Session(engine) as session:
        incomplete = maintenance.add_question(session, alice, question_payload(
            bank_id, stem="不完整的题", source=""))

        with pytest.raises(MaintenanceError) as rejected:
            maintenance.set_question_status(session, alice, incomplete["id"], "active")
        assert rejected.value.code == "invalid_question"
        assert "来源说明不能为空" in rejected.value.message
        assert maintenance.get_question(session, alice, incomplete["id"])["status"] == "pending"

        assert maintenance.set_question_status(session, alice, incomplete["id"], "suspended") == {
            "id": incomplete["id"], "status": "suspended"}

        with pytest.raises(MaintenanceError) as bad_status:
            maintenance.set_question_status(session, alice, incomplete["id"], "deleted")
        assert bad_status.value.code == "invalid_status"


def test_every_operation_is_owner_scoped(db):
    engine, alice, bob = db
    bank_id, question = seeded(db)
    with Session(engine) as session:
        for call in (
            lambda: maintenance.get_question(session, bob, question["id"]),
            lambda: maintenance.edit_question(session, bob, question["id"], QuestionUpdate(difficulty=1)),
            lambda: maintenance.set_question_status(session, bob, question["id"], "active"),
            lambda: maintenance.search_questions(session, bob, bank_id=bank_id),
            lambda: maintenance.import_bank(session, bob, bank_id, "x.json", b"{}"),
            lambda: maintenance.export_bank(session, bob, bank_id, "json"),
        ):
            with pytest.raises(MaintenanceError) as denied:
                call()
            assert denied.value.code in {"question_not_found", "bank_not_found"}

        assert maintenance.search_questions(session, bob)["total"] == 0
        assert maintenance.list_banks(session, bob)[0]["is_default"] is True
        assert [bank["name"] for bank in maintenance.list_banks(session, bob)] == ["默认题库"]
        assert [bank["name"] for bank in maintenance.list_banks(session, alice)] == ["Python 基础", "默认题库"]
        assert maintenance.get_question(session, alice, question["id"])["id"] == question["id"]


def test_search_validates_pagination_and_status_and_finds_by_keyword(db):
    engine, alice, _ = db
    bank_id, question = seeded(db)
    with Session(engine) as session:
        with pytest.raises(MaintenanceError) as page:
            maintenance.search_questions(session, alice, limit=101)
        assert page.value.code == "invalid_pagination"

        with pytest.raises(MaintenanceError) as status:
            maintenance.search_questions(session, alice, status="deleted")
        assert status.value.code == "invalid_status"

        found = maintenance.search_questions(session, alice, q="表达式", bank_id=bank_id, status="pending")
        assert found["total"] == 1 and found["items"][0]["id"] == question["id"]
        assert maintenance.search_questions(session, alice, q="找不到")[ "total"] == 0


def test_transfer_helpers_map_errors_and_roundtrip(db):
    engine, alice, _ = db
    bank_id, _ = seeded(db)
    with Session(engine) as session:
        with pytest.raises(MaintenanceError) as fmt:
            maintenance.export_bank(session, alice, bank_id, "xml")
        assert fmt.value.code == "invalid_format"

        with pytest.raises(MaintenanceError) as bad_import:
            maintenance.import_bank(session, alice, bank_id, "bad.json", b"not json")
        assert bad_import.value.code == "invalid_import"

        exported = json.loads(maintenance.export_bank(session, alice, bank_id, "json"))
        assert exported["format"] == "moneytotip-bank" and len(exported["questions"]) == 1
        assert maintenance.export_bank(session, alice, bank_id, "csv").startswith(b"\xef\xbb\xbf")
