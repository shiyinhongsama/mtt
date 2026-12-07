"""题库批量确认、编辑校验与学习历史删除保护。"""

from sqlmodel import Session, select

from mtt.corpus.models import Question
from mtt.corpus.service import create_question
from mtt.db import engine


def test_delete_question_with_history_requires_suspend(client, auth, active_question):
    reviewed = client.post("/api/v1/reviews", headers=auth, json={
        "question_id": active_question.id, "client_id": "delete-history-guard",
        "correct": True, "rating": "good"})
    assert reviewed.status_code == 201

    response = client.delete(f"/api/v1/questions/{active_question.id}", headers=auth)

    assert response.status_code == 409
    assert "suspend" in response.json()["detail"]
    assert client.get(f"/api/v1/questions/{active_question.id}", headers=auth).status_code == 200


def test_bulk_confirm_keeps_invalid_items_pending(client, auth, admin):
    user_id, _ = admin
    with Session(engine) as session:
        valid = create_question(session, user_id, "有效待确认题", "答案", qtype="blank",
                                source="test.md", status="pending")
        invalid = create_question(session, user_id, "缺答案待确认题", "", qtype="blank",
                                  source="test.md", status="pending")
        valid_id, invalid_id = valid.id, invalid.id

    response = client.post("/api/v1/questions/bulk-confirm", headers=auth,
                           json={"ids": [valid_id, invalid_id]})

    assert response.status_code == 200
    assert response.json()["confirmed_ids"] == [valid_id]
    assert response.json()["failures"] == [{"id": invalid_id, "reason": "答案不能为空"}]
    assert client.get(f"/api/v1/questions/{valid_id}", headers=auth).json()["status"] == "active"
    assert client.get(f"/api/v1/questions/{invalid_id}", headers=auth).json()["status"] == "pending"


def test_bulk_status_explicit_ids_report_partial_validation_failures(client, auth, admin):
    user_id, _ = admin
    with Session(engine) as session:
        valid = create_question(session, user_id, "有效待确认题", "答案", qtype="blank",
                                source="test.md", status="pending")
        invalid = create_question(session, user_id, "缺来源待确认题", "答案", qtype="blank",
                                  source="", status="pending")
        valid_id, invalid_id = valid.id, invalid.id

    response = client.post("/api/v1/questions/bulk-status", headers=auth,
                           json={"ids": [valid_id, invalid_id], "target_status": "active"})

    assert response.status_code == 200
    body = response.json()
    assert body["changed_ids"] == [valid_id]
    assert body["failures"] == [{"id": invalid_id, "stem": "缺来源待确认题", "reason": "来源说明不能为空"}]
    assert client.get(f"/api/v1/questions/{invalid_id}", headers=auth).json()["status"] == "pending"


def test_bulk_status_all_filtered_exclusion_owner_and_history(client, auth, admin):
    from mtt.identity.service import create_user
    from mtt.schedule.models import ReviewLog
    from mtt.timeutil import utcnow

    user_id, _ = admin
    with Session(engine) as session:
        selected = create_question(session, user_id, "Java 线程状态", "RUNNABLE", qtype="blank",
                                   source="test.md", status="pending")
        excluded = create_question(session, user_id, "Java 锁", "synchronized", qtype="blank",
                                   source="test.md", status="pending")
        other_status = create_question(session, user_id, "Java 已入队", "active", qtype="blank",
                                       source="test.md", status="active")
        other_owner = create_user(session, "other-bulk", password="pw")[0]
        foreign = create_question(session, other_owner.id, "Java 其他账号", "私有", qtype="blank",
                                  source="test.md", status="pending")
        session.add(ReviewLog(user_id=user_id, question_id=selected.id,
                              client_id="bulk-history", correct=True, rating="good",
                              duration_ms=0, is_help_request=False, reviewed_at=utcnow()))
        session.commit()
        selected_id, excluded_id = selected.id, excluded.id
        other_status_id, foreign_id = other_status.id, foreign.id

    response = client.post("/api/v1/questions/bulk-status", headers=auth, json={
        "all_filtered": True, "q": "Java", "source_status": "pending",
        "excluded_ids": [excluded_id], "target_status": "suspended",
    })

    assert response.status_code == 200
    assert response.json()["matched"] == 1
    assert response.json()["changed_ids"] == [selected_id]
    assert client.get(f"/api/v1/questions/{selected_id}", headers=auth).json()["status"] == "suspended"
    assert client.get(f"/api/v1/questions/{excluded_id}", headers=auth).json()["status"] == "pending"
    assert client.get(f"/api/v1/questions/{other_status_id}", headers=auth).json()["status"] == "active"
    with Session(engine) as session:
        assert session.exec(
            select(ReviewLog).where(ReviewLog.client_id == "bulk-history")).first() is not None
        assert session.get(Question, foreign_id).status == "pending"


def test_update_rejects_invalid_question(client, auth):
    question = client.post("/api/v1/questions", headers=auth, json={
        "stem": "原题面", "answer": "原答案", "qtype": "blank", "source": "test.md"}).json()

    response = client.patch(f"/api/v1/questions/{question['id']}", headers=auth,
                            json={"answer": "  "})

    assert response.status_code == 422
    assert response.json()["detail"] == "答案不能为空"
    assert client.get(f"/api/v1/questions/{question['id']}", headers=auth).json()["answer"] == "原答案"
