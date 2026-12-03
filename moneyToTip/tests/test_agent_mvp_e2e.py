"""v0.2.0 MVP E2E（计划 B4）：管理员登录 → 列出题库 → 对话创建 pending → 审批 active →
搜索可见 → 导出 JSON → 刷新恢复会话与任务。

模型用脚本化 FakeGateway，每轮用真实资源 id 填脚本；题库写入只通过 worker 的工具应用发生。
"""

import json

from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from sqlmodel import Session

import mtt.db
from mtt.agent_runtime.worker import AgentWorker
from mtt.main import create_app
from tests.test_agent_worker_tools import ScriptedGateway, call

BASE = "/api/v1/agent"


def test_console_agent_mvp_end_to_end(client, auth, admin):
    engine = mtt.db.engine
    gateway = ScriptedGateway()
    worker = AgentWorker(gateway=gateway, engine=engine, worker_id="e2e", checkpointer=InMemorySaver())

    def drain(target_run_id):
        while worker.run_once() not in (target_run_id, None):
            pass

    def ask(content: str) -> dict:
        response = client.post(f"{BASE}/sessions/{session_id}/messages", headers=auth,
                               json={"client_message_id": content, "content": content})
        assert response.status_code == 201, response.text
        return response.json()["run"]

    # 1. 管理员已登录（auth fixture）；发起对话：列出题库
    session_id = client.post(f"{BASE}/sessions", headers=auth, json={"mode": "manage", "title": "MVP"}).json()["id"]
    bank_id = client.get("/api/v1/questions/banks", headers=auth).json()[0]["id"]
    gateway.script = [[call("banks_list")], "已列出你的题库。"]
    run = ask("列出我的题库")
    drain(run["id"])
    assert client.get(f"{BASE}/runs/{run['id']}", headers=auth).json()["status"] == "succeeded"
    first_call_tools = gateway.complete_calls[0]["tools"]
    assert any(t["function"]["name"] == "banks_list" for t in first_call_tools)

    # 2. 对话创建 pending 题
    gateway.script = [[call("questions_create", stem="TCP 和 UDP 的核心区别是什么？",
                            answer="TCP 面向连接且可靠，UDP 无连接", qtype="qa",
                            source="网络笔记", tags=["网络"], bank_id=bank_id)], "已创建一道待确认题。"]
    run = ask("添加一道网络题")
    drain(run["id"])
    pending = client.get("/api/v1/questions?status=pending&page_size=100", headers=auth).json()["items"]
    created = next(q for q in pending if "TCP" in q["stem"])
    assert created["status"] == "pending", "未确认前不进复习队列"

    # 3. 对话要求确认 active → run 等待审批，题目仍未变
    gateway.script = [[call("questions_set_status", question_ids=[created["id"]], status="active")],
                      "已生成确认审批。"]
    run = ask("把刚那道题设为复习中")
    drain(run["id"])
    assert client.get(f"{BASE}/runs/{run['id']}", headers=auth).json()["status"] == "waiting_approval"
    assert client.get(f"/api/v1/questions/{created['id']}", headers=auth).json()["status"] == "pending"
    card = next(a for a in client.get(f"{BASE}/approvals?status=pending", headers=auth).json()
                if a["run_id"] == run["id"])
    assert card["args"]["question_ids"] == [created["id"]]
    assert card["preview"]["changes"][0]["after"]["status"] == "active"
    assert card["payload_hash"] and card["risk"] == "R2"

    # 4. 批准 → worker 应用 → 题目 active、搜索可见
    approved = client.post(f"{BASE}/approvals/{card['id']}/approve", headers=auth)
    assert approved.status_code == 200 and approved.json()["run"]["status"] == "queued"
    gateway.script = ["已确认 1 道题进入复习。"]
    drain(run["id"])
    final_run = client.get(f"{BASE}/runs/{run['id']}", headers=auth).json()
    assert final_run["status"] == "succeeded", final_run
    assert final_run["result"]["side_effects"][0]["applied"]["confirmed"] == [created["id"]]
    active = client.get("/api/v1/questions?status=active&page_size=100", headers=auth).json()["items"]
    assert any(q["id"] == created["id"] for q in active), "审批后搜索可见"
    assert client.get(f"{BASE}/approvals/{card['id']}", headers=auth).json()["status"] == "applied"
    with Session(engine) as session:
        from mtt.corpus.models import Question
        assert session.get(Question, created["id"]).status == "active"

    # 5. 导出 JSON → artifact 可下载，内容含刚才的题
    gateway.script = [[call("banks_export", bank_id=bank_id, format="json")], "已导出 JSON。"]
    run = ask("导出题库")
    drain(run["id"])
    artifacts = client.get(f"{BASE}/artifacts?type=bank_export", headers=auth).json()
    assert artifacts, "导出必须产生 artifact"
    downloaded = client.get(artifacts[0]["download_url"], headers=auth)
    assert downloaded.status_code == 200
    exported = json.loads(downloaded.content.decode("utf-8"))
    assert exported["format"] == "moneytotip-bank"
    assert any("TCP" in q["stem"] for q in exported["questions"])
    reply = client.get(f"{BASE}/sessions/{session_id}/messages", headers=auth).json()[-1]
    assert any(p["type"] == "artifact" for p in reply["parts"]), "回复里带 artifact 下载部件"

    # 6. 刷新/重启恢复：新 app 实例仍能读到会话、消息、Run 与审批；重放不新增 run
    restarted = TestClient(create_app())
    with restarted:
        messages = restarted.get(f"{BASE}/sessions/{session_id}/messages", headers=auth).json()
        assert [m["role"] for m in messages].count("user") == 4
        assert [m["role"] for m in messages].count("assistant") == 4
        assert restarted.get(f"{BASE}/runs/{run['id']}", headers=auth).json()["status"] == "succeeded"
        runs = restarted.get(f"{BASE}/runs?session_id={session_id}", headers=auth).json()
        assert len(runs) == 4, "四轮消息各一个 run；重放不新增"
        replay = restarted.post(f"{BASE}/sessions/{session_id}/messages", headers=auth,
                                json={"client_message_id": "导出题库", "content": "导出题库"})
        assert replay.status_code == 200 and replay.json()["created"] is False
        assert len(restarted.get(f"{BASE}/runs?session_id={session_id}", headers=auth).json()) == 4
