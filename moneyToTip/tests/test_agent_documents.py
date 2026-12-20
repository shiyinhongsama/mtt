from io import BytesIO
import json
from datetime import timedelta

import pytest
from docx import Document
from pypdf import PdfWriter
from sqlmodel import Session

from mtt.agent_runtime import generation, runs, service
from mtt.agent_runtime.generation import GenerationOutput, GeneratedQuestion
from mtt.db import engine
from mtt.timeutil import utcnow


class FakeGateway:
    def __init__(self, block_id=2):
        self.block_id = block_id

    def structured(self, _messages, _schema):
        return GenerationOutput(questions=[
            GeneratedQuestion(
                block_id=self.block_id, stem="Java 中 start() 和 run() 有什么区别？",
                answer="start() 创建并调度新线程，run() 是普通方法调用。",
                qtype="qa", explanation="线程创建方式不同。",
                evidence_quote="start() 创建并调度新线程",
            ),
            GeneratedQuestion(
                block_id=self.block_id, stem="证据错误的题", answer="错误答案", qtype="qa",
                evidence_quote="这段原文不存在",
            ),
        ])


def upload(client, auth, filename: str, content: bytes, mime: str):
    return client.post("/api/v1/agent/documents", headers=auth,
                       files={"file": (filename, content, mime)})


def test_document_generate_edit_and_accept_pending(client, auth):
    content = """# Java 线程基础\n\nstart() 创建并调度新线程，run() 只是普通方法调用。\n"""
    uploaded = upload(client, auth, "java.md", content.encode(), "text/markdown")
    assert uploaded.status_code == 201
    document = uploaded.json()
    assert document["status"] == "ready"
    blocks = client.get(f"/api/v1/agent/documents/{document['id']}/blocks", headers=auth).json()
    assert any(block["kind"] == "heading" for block in blocks)
    assert blocks[0]["locator"]["heading_path"] == ["Java 线程基础"]

    generated = client.post(f"/api/v1/agent/documents/{document['id']}/generate",
                            headers=auth, json={"count": 2})
    assert generated.status_code == 201
    run_id = generated.json()["run"]["id"]
    with Session(engine) as session:
        run = service.get_run(session, 1, run_id)
        result = generation.generate_candidates(session, run, FakeGateway())
    assert result["report"]["created"] == 2

    candidates = client.get(f"/api/v1/agent/candidates?run_id={run_id}", headers=auth).json()
    assert len(candidates) == 2
    assert {item["status"] for item in candidates} == {"draft", "needs_fix"}
    valid = next(item for item in candidates if item["status"] == "draft")
    accepted = client.post(f"/api/v1/agent/candidates/{valid['id']}/accept", headers=auth)
    assert accepted.status_code == 200
    assert accepted.json()["question"]["status"] == "pending"
    assert "行" in accepted.json()["question"]["source"]

    invalid = next(item for item in candidates if item["status"] == "needs_fix")
    rejected = client.post(f"/api/v1/agent/candidates/{invalid['id']}/accept", headers=auth)
    assert rejected.status_code == 400
    fixed = client.patch(f"/api/v1/agent/candidates/{invalid['id']}", headers=auth,
                         json={"evidence_quote": "start() 创建并调度新线程"})
    assert fixed.status_code == 200 and fixed.json()["status"] == "draft"
    accepted_fix = client.post(f"/api/v1/agent/candidates/{invalid['id']}/accept", headers=auth)
    assert accepted_fix.status_code == 200
    assert accepted_fix.json()["question"]["status"] == "pending"


def test_pdf_without_text_requires_ocr_and_docx_blocks(client, auth):
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    buffer = BytesIO()
    writer.write(buffer)
    uploaded = upload(client, auth, "scan.pdf", buffer.getvalue(), "application/pdf")
    assert uploaded.status_code == 201
    document = uploaded.json()
    assert document["status"] == "needs_ocr"
    generated = client.post(f"/api/v1/agent/documents/{document['id']}/generate", headers=auth)
    assert generated.status_code == 422

    word = Document()
    word.add_heading("线程池", level=1)
    word.add_paragraph("线程池复用线程并管理任务队列。")
    table = word.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "核心线程数"
    table.cell(0, 1).text = "最大线程数"
    word_buffer = BytesIO()
    word.save(word_buffer)
    docx_response = upload(client, auth, "pool.docx", word_buffer.getvalue(),
                           "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    assert docx_response.status_code == 201
    docx_doc = docx_response.json()
    blocks = client.get(f"/api/v1/agent/documents/{docx_doc['id']}/blocks", headers=auth).json()
    assert any(block["kind"] == "heading" for block in blocks)
    assert any(block["kind"] == "table" for block in blocks)


def test_upload_and_generation_limits_are_configurable(client, auth, monkeypatch):
    from mtt.config import settings

    uploaded = upload(client, auth, "java.md", b"# Java\n\nstart() creates a thread.", "text/markdown")
    assert uploaded.status_code == 201
    monkeypatch.setattr(settings, "agent_document_max_upload_bytes", 8)
    rejected = upload(client, auth, "large.md", b"0123456789", "text/markdown")
    assert rejected.status_code == 413
    assert "8" in rejected.text

    monkeypatch.setattr(settings, "agent_generation_max_count", 1)
    response = client.post(f"/api/v1/agent/documents/{uploaded.json()['id']}/generate",
                           headers=auth, json={"count": 2})
    assert response.status_code == 422
    assert "1" in response.text
    status = client.get("/api/v1/agent/model/status", headers=auth).json()
    assert status["generation_max_count"] == 1
    assert status["document_max_upload_bytes"] == 8


def test_nul_characters_are_escaped_for_postgres(client, auth):
    response = upload(client, auth, "nul.md", b"# Java\n\nstart() \x00 creates a thread.", "text/markdown")
    assert response.status_code == 201
    document = response.json()
    assert document["status"] == "ready"
    assert document["quality_report"]["nul_escaped"] == 1
    blocks = client.get(f"/api/v1/agent/documents/{document['id']}/blocks", headers=auth).json()
    assert "\\u0000" in blocks[-1]["text"]
    assert "\x00" not in blocks[-1]["text"]

    payload = {
        "format": "moneytotip-bank", "version": 1,
        "questions": [{"stem": "含 NUL 的题", "answer": "含 \x00 答案", "qtype": "qa", "source": "test.md"}],
    }
    bank = client.post("/api/v1/questions/banks", headers=auth, json={"name": "NUL 题库"}).json()
    imported = client.post(f"/api/v1/questions/banks/{bank['id']}/import", headers=auth,
                           files={"file": ("nul.json", json.dumps(payload, ensure_ascii=False).encode(), "application/json")})
    assert imported.status_code == 200, imported.text
    question = client.get("/api/v1/questions?q=NUL&status=pending", headers=auth).json()["items"][0]
    assert "\\u0000" in question["answer"]
    assert "\x00" not in question["answer"]


def test_generation_run_can_execute_in_worker(client, auth):
    uploaded = upload(client, auth, "java.md", b"start() creates a thread.", "text/markdown")
    generated = client.post(f"/api/v1/agent/documents/{uploaded.json()['id']}/generate",
                         headers=auth, json={})
    assert generated.status_code == 201, generated.text
    run_id = generated.json()["run"]["id"]
    block_id = client.get(f"/api/v1/agent/documents/{uploaded.json()['id']}/blocks", headers=auth).json()[-1]["id"]
    from mtt.agent_runtime.worker import AgentWorker
    worker = AgentWorker(gateway=FakeGateway(block_id=block_id), worker_id="document-test")
    with Session(engine) as session:
        run = service.get_run(session, 1, run_id)
        run.status = "running"
        run.lease_owner = worker.worker_id
        run.lease_expires_at = utcnow() + timedelta(seconds=60)
        session.add(run)
        session.commit()
    worker.execute_run(run_id)
    with Session(engine) as session:
        finished = service.get_run(session, 1, run_id)
        status, result = finished.status, json.loads(finished.result)
    assert status == "succeeded", result
    assert result["report"]["created"] == 2
