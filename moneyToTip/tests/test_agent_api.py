"""Agent API：会话、消息、Run 与 SSE 事件重放（设计 §11）。

SSE 用同步 generator + 轮询事件表，断线后用 Last-Event-ID 续传；run 终态后流正常关闭。
"""

import json
import re

import pytest
from sqlmodel import Session

from mtt.agent_runtime import events
from mtt.agent_runtime.models import AgentRun
from mtt.db import engine
from mtt.identity.service import create_user

BASE = "/api/v1/agent"


@pytest.fixture(scope="session")
def other_auth(client):
    with Session(engine) as session:
        _, token = create_user(session, "agent-other", password="local-test-password")
    return {"Authorization": f"Bearer {token}"}


def make_session(client, auth, **body) -> int:
    response = client.post(f"{BASE}/sessions", headers=auth, json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def post_message(client, auth, session_id, client_message_id, content="你好") -> dict:
    return client.post(f"{BASE}/sessions/{session_id}/messages", headers=auth,
                       json={"client_message_id": client_message_id, "content": content})


def test_session_lifecycle_and_owner_isolation(client, auth, other_auth):
    created = client.post(f"{BASE}/sessions", headers=auth, json={"title": " 整理题库 ", "mode": "manage"})
    assert created.status_code == 201
    session_id = created.json()["id"]
    assert created.json()["title"] == "整理题库" and created.json()["mode"] == "manage"
    assert created.json()["archived_at"] is None

    assert session_id in [s["id"] for s in client.get(f"{BASE}/sessions", headers=auth).json()]
    assert client.get(f"{BASE}/sessions/{session_id}", headers=auth).json()["title"] == "整理题库"

    patched = client.patch(f"{BASE}/sessions/{session_id}", headers=auth,
                           json={"title": "改名", "archived": True})
    assert patched.status_code == 200 and patched.json()["title"] == "改名"
    assert patched.json()["archived_at"] is not None
    assert session_id not in [s["id"] for s in client.get(f"{BASE}/sessions", headers=auth).json()]
    assert session_id in [s["id"] for s in client.get(f"{BASE}/sessions?include_archived=true",
                                                      headers=auth).json()]

    assert client.get(f"{BASE}/sessions/{session_id}", headers=other_auth).status_code == 404
    assert client.patch(f"{BASE}/sessions/{session_id}", headers=other_auth,
                        json={"title": "劫持"}).status_code == 404
    assert client.get(f"{BASE}/sessions", headers=other_auth).json() == []

    assert client.post(f"{BASE}/sessions", headers=auth, json={"mode": "teleport"}).status_code == 422
    assert client.post(f"{BASE}/sessions", json={"title": "无凭证"}).status_code == 401


def test_post_message_is_idempotent_and_runs_a_queued_run(client, auth):
    session_id = make_session(client, auth)

    first = post_message(client, auth, session_id, "c-1", "列出我的题库")
    assert first.status_code == 201, first.text
    body = first.json()
    assert body["created"] is True and body["run"]["status"] == "queued"
    assert body["message"]["role"] == "user" and body["message"]["content"] == "列出我的题库"
    assert body["run"]["session_id"] == session_id and body["run"]["deadline_at"] is not None

    replay = post_message(client, auth, session_id, "c-1", "网络重试时内容不同也算重放")
    assert replay.status_code == 200, replay.text
    assert replay.json()["created"] is False
    assert replay.json()["message"]["id"] == body["message"]["id"]
    assert replay.json()["run"]["id"] == body["run"]["id"]

    second = post_message(client, auth, session_id, "c-2", "第二条")
    assert second.status_code == 201 and second.json()["run"]["id"] != body["run"]["id"]

    messages = client.get(f"{BASE}/sessions/{session_id}/messages", headers=auth).json()
    assert [m["client_message_id"] for m in messages] == ["c-1", "c-2"]
    assert messages[0]["content"] == "列出我的题库"

    assert post_message(client, auth, session_id, "   ").status_code == 422
    assert post_message(client, auth, session_id, "").status_code == 422

    run = client.get(f"{BASE}/runs/{body['run']['id']}", headers=auth)
    assert run.status_code == 200 and run.json()["status"] == "queued"

    cancelled = client.post(f"{BASE}/runs/{body['run']['id']}/cancel", headers=auth)
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"

    queued = client.get(f"{BASE}/runs?status=queued", headers=auth).json()
    assert [r["id"] for r in queued] == [second.json()["run"]["id"]]
    all_runs = client.get(f"{BASE}/runs?session_id={session_id}", headers=auth).json()
    assert {r["status"] for r in all_runs} == {"queued", "cancelled"}


def test_runs_and_messages_are_owner_scoped(client, auth, other_auth):
    session_id = make_session(client, auth)
    run_id = post_message(client, auth, session_id, "c-1").json()["run"]["id"]

    assert client.get(f"{BASE}/runs/{run_id}", headers=other_auth).status_code == 404
    assert client.post(f"{BASE}/runs/{run_id}/cancel", headers=other_auth).status_code == 404
    assert client.get(f"{BASE}/sessions/{session_id}/messages", headers=other_auth).status_code == 404
    assert post_message(client, other_auth, session_id, "c-x").status_code == 404
    assert client.get(f"{BASE}/runs/{run_id}/events", headers=other_auth).status_code == 404
    assert client.get(f"{BASE}/runs/999999", headers=auth).status_code == 404
    assert client.get(f"{BASE}/runs", headers=other_auth).json() == []


def test_archived_session_rejects_new_messages(client, auth):
    session_id = make_session(client, auth)
    client.patch(f"{BASE}/sessions/{session_id}", headers=auth, json={"archived": True})
    assert post_message(client, auth, session_id, "c-1").status_code == 409


def stream(client, auth, run_id, headers=None, **params) -> str:
    params.setdefault("poll_seconds", 0.05)
    query = "&".join(f"{k}={v}" for k, v in params.items())
    with client.stream("GET", f"{BASE}/runs/{run_id}/events" + (f"?{query}" if query else ""),
                       headers={**auth, **(headers or {})}) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        return "".join(response.iter_text())


def sse_frames(body: str) -> list[tuple[str, str]]:
    """把 SSE 文本解析成 (event, data) 列表，忽略注释心跳。"""
    frames = []
    for block in body.split("\n\n"):
        event, data = "", ""
        for line in block.splitlines():
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data += line[5:].strip()
        if event:
            frames.append((event, data))
    return frames


def test_sse_replays_persisted_events_and_closes_after_terminal(client, auth):
    session_id = make_session(client, auth)
    run_id = post_message(client, auth, session_id, "c-1").json()["run"]["id"]

    # 模拟 worker：事件先落库，再改状态
    with Session(engine) as session:
        events.record_event(session, run_id, "run.status", {"status": "running"})
        events.record_event(session, run_id, "message.completed", {"text": "你好，有什么可以帮你？"})
        events.record_event(session, run_id, "run.status", {"status": "succeeded"})
        run = session.get(AgentRun, run_id)
        run.status, run.finished_at = "succeeded", run.created_at
        session.add(run)
        session.commit()

    body = stream(client, auth, run_id)
    frames = sse_frames(body)
    assert [event for event, _ in frames] == [
        "run.status", "message.completed", "run.status", "close"]
    assert json.loads(frames[1][1]) == {"text": "你好，有什么可以帮你？"}
    ids = [int(value) for value in re.findall(r"^id: (\d+)$", body, flags=re.M)]
    assert len(ids) == 3 and ids == sorted(ids) and len(set(ids)) == 3, "每帧带递增 id 供 Last-Event-ID 续传"
    assert json.loads(frames[-1][1]) == {"status": "succeeded"}

    first_id = ids[0]
    resumed = sse_frames(stream(client, auth, run_id, headers={"Last-Event-ID": str(first_id)}))
    assert [event for event, _ in resumed] == ["message.completed", "run.status", "close"]

    tail = sse_frames(stream(client, auth, run_id, headers={"Last-Event-ID": "999"}))
    assert [event for event, _ in tail] == ["close"]

    query = sse_frames(stream(client, auth, run_id, after=first_id + 1))
    assert [event for event, _ in query] == ["run.status", "close"]


def test_sse_keeps_streaming_until_timeout_for_live_runs(client, auth):
    session_id = make_session(client, auth)
    run_id = post_message(client, auth, session_id, "c-1").json()["run"]["id"]

    body = stream(client, auth, run_id, max_seconds=0.3, poll_seconds=0.05)
    frames = sse_frames(body)
    assert frames == [], "未结束且无新事件时不伪造完成；客户端凭 Last-Event-ID 重连"
    assert body.startswith(":"), "以注释心跳开头，代理不会把空闲连接当成断开"
