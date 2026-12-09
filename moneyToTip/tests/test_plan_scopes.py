from mtt.corpus.service import create_question


def create(client, auth, stem, **kwargs):
    return client.post("/api/v1/questions", headers=auth, json={
        "stem": stem, "answer": "答案", "qtype": "blank", "source": "scope-test.md",
        "status": "active", **kwargs,
    }).json()


def test_tag_plan_filters_exact_tags_and_submission_scope(client, auth, admin):
    java = create(client, auth, "Java 线程", tags=["Java", "多线程"])
    javascript = create(client, auth, "JavaScript 线程", tags=["JavaScript"])
    other = create(client, auth, "Python 线程", tags=["Python"])
    plan = client.post("/api/v1/plans", headers=auth, json={
        "name": "Java 每日两题", "scope_type": "tag", "tags": ["Java"], "daily_goal": 2,
    }).json()
    assert plan["scope_type"] == "tag" and plan["tags"] == ["Java"]

    due = client.get("/api/v1/reviews/due?scope_type=tag&tags=Java", headers=auth)
    assert due.status_code == 200
    ids = {item["id"] for item in due.json()}
    assert java["id"] in ids
    assert javascript["id"] not in ids and other["id"] not in ids

    rejected = client.post("/api/v1/reviews", headers=auth, json={
        "question_id": javascript["id"], "client_id": "scope-outside-tag",
        "correct": True, "rating": "good", "plan_id": plan["id"],
    })
    assert rejected.status_code == 409

    from mtt.data.service import wipe_data
    from mtt.db import engine
    from sqlmodel import Session
    with Session(engine) as session:
        wipe_data(session, admin[0])


def test_multi_bank_and_category_scopes_drive_due_and_progress(client, auth, admin):
    first = client.post("/api/v1/questions/banks", headers=auth, json={"name": "范围 A"}).json()
    second = client.post("/api/v1/questions/banks", headers=auth, json={"name": "范围 B"}).json()
    third = client.post("/api/v1/questions/banks", headers=auth, json={"name": "范围外"}).json()
    root = client.post("/api/v1/questions/categories", headers=auth, json={"name": "后端"}).json()
    leaf = client.post("/api/v1/questions/categories", headers=auth,
                       json={"name": "Java", "parent_id": root["id"]}).json()
    other_cat = client.post("/api/v1/questions/categories", headers=auth, json={"name": "前端"}).json()

    q1 = create(client, auth, "范围 A 题", bank_id=first["id"], category_id=root["id"])
    q2 = create(client, auth, "范围 B 题", bank_id=second["id"], category_id=leaf["id"])
    excluded_bank = create(client, auth, "其他题库", bank_id=third["id"], category_id=other_cat["id"])
    excluded_category = create(client, auth, "其他分类", bank_id=first["id"], category_id=other_cat["id"])

    plan = client.post("/api/v1/plans", headers=auth, json={
        "name": "多题库计划", "scope_type": "bank", "bank_ids": [first["id"], second["id"]],
        "daily_goal": 2,
    }).json()
    due = client.get(f"/api/v1/reviews/due?scope_type=bank&bank_ids={first['id']},{second['id']}", headers=auth).json()
    ids = {item["id"] for item in due}
    assert {q1["id"], q2["id"]} <= ids and excluded_bank["id"] not in ids
    for index, question in enumerate((q1, q2)):
        response = client.post("/api/v1/reviews", headers=auth, json={
            "question_id": question["id"], "client_id": f"multi-bank-{index}",
            "correct": True, "rating": "good", "plan_id": plan["id"],
        })
        assert response.status_code == 201
    current = next(p for p in client.get("/api/v1/plans", headers=auth).json() if p["id"] == plan["id"])
    assert current["today_done"] == 2 and current["goal_met"] is True

    category_plan = client.post("/api/v1/plans", headers=auth, json={
        "name": "后端分类", "scope_type": "category", "category_ids": [root["id"]], "daily_goal": 2,
    }).json()
    category_one = create(client, auth, "分类根节点新题", bank_id=first["id"], category_id=root["id"])
    category_two = create(client, auth, "分类后代新题", bank_id=second["id"], category_id=leaf["id"])
    category_due = client.get(f"/api/v1/reviews/due?scope_type=category&category_ids={root['id']}", headers=auth).json()
    category_ids = {item["id"] for item in category_due}
    assert {category_one["id"], category_two["id"]} <= category_ids
    assert excluded_category["id"] not in category_ids
    outside = client.post("/api/v1/reviews", headers=auth, json={
        "question_id": excluded_category["id"], "client_id": "scope-outside-category",
        "correct": True, "rating": "good", "plan_id": category_plan["id"],
    })
    assert outside.status_code == 409

    from mtt.data.service import wipe_data
    from mtt.db import engine
    from sqlmodel import Session
    with Session(engine) as session:
        wipe_data(session, admin[0])
