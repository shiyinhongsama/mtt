"""基于文档块的候选面试题生成、证据校验与人工接受。"""

import hashlib
import json

from pydantic import BaseModel, Field
from sqlmodel import Session, select

from mtt.agent_runtime import events, runs, service, steps
from mtt.agent_runtime.documents import list_blocks, owned_version
from mtt.agent_runtime.documents_models import AgentDocumentBlock, AgentGenerationCandidate
from mtt.corpus.maintenance import add_question
from mtt.corpus.schemas import QuestionCreate
from mtt.corpus.validation import validate_question
from mtt.corpus.models import Question
from mtt.config import settings
from mtt.llm.gateway import ModelError, ModelGateway, Usage
from mtt.timeutil import utcnow

QTYPES = {"choice", "blank", "judge", "qa", "scenario"}
MAX_SOURCE_CHARS = 14000


class GeneratedQuestion(BaseModel):
    block_id: int
    stem: str
    answer: str
    qtype: str = "qa"
    options: list[str] = []
    explanation: str = ""
    difficulty: int = Field(default=3, ge=1, le=5)
    tags: list[str] = []
    evidence_quote: str


class GenerationOutput(BaseModel):
    questions: list[GeneratedQuestion]


def _dedupe_hash(stem: str, answer: str) -> str:
    normalized = " ".join((stem or "").split()) + "\n" + " ".join((answer or "").split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _source_text(block: dict) -> str:
    locator = block["locator"]
    parts = [f"[{locator.get('format', 'document')}]"]
    if "page" in locator:
        parts.append(f"第 {locator['page']} 页")
    if "line_start" in locator:
        parts.append(f"行 {locator['line_start']}–{locator['line_end']}")
    if "paragraph" in locator:
        parts.append(f"段落 {locator['paragraph']}")
    if "table" in locator:
        parts.append(f"表 {locator['table']} 行 {locator.get('row', '?')}")
    if locator.get("heading_path"):
        parts.append(" / ".join(locator["heading_path"]))
    return " · ".join(parts)


def _context(blocks: list[dict]) -> str:
    chunks: list[str] = []
    total = 0
    for block in blocks:
        if block["kind"] == "heading":
            continue
        content = f"\n[Block {block['id']} · {_source_text(block)}]\n{block['text']}\n"
        if total + len(content) > MAX_SOURCE_CHARS:
            break
        chunks.append(content)
        total += len(content)
    return "".join(chunks)


def generate_candidates(session: Session, run, gateway: ModelGateway) -> dict:
    """从 run.result 的 document_version_id/count/bank_id 生成候选并回复任务链接。"""
    params = json.loads(run.result or "{}")
    version = owned_version(session, run.owner_id, params["document_version_id"])
    if version.status == "needs_ocr":
        raise ModelError("当前 PDF 没有可提取文本，请先进行 OCR 或上传文本型文档")
    blocks = list_blocks(session, run.owner_id, version.id)
    context = _context(blocks)
    if not context.strip():
        raise ModelError("文档没有可用于出题的正文内容")
    count = max(1, min(settings.agent_generation_max_count, int(params.get("count", 10))))
    prompt = [
        {"role": "system", "content": (
            "你是面试题出题助手。只根据给定文档块出题，每题只考一个清晰知识点，答案唯一且能被原文证据支持。"
            "输出 JSON。每题必须给出 block_id、stem、answer、qtype、options、explanation、difficulty、tags、evidence_quote。"
            "qtype 只能是 choice/blank/judge/qa/scenario；choice 至少两个选项且 answer 必须完全等于其中一个选项。"
            "evidence_quote 必须是对应 block 的连续原文，不得改写。不要编造数字、版本、API 或来源。")},
        {"role": "user", "content": f"请根据以下文档生成 {count} 道中文面试题：\n{context}"},
    ]
    timer = steps.StepTimer()
    result = gateway.structured(prompt, GenerationOutput)
    usage = Usage()
    steps.record_step(session, run, type="model", tool="generate_questions", status="succeeded",
                      args_summary={"document_version_id": version.id, "count": count},
                      duration_ms=timer.duration_ms)
    by_id = {block["id"]: block for block in blocks}
    created: list[int] = []
    needs_fix = 0
    duplicates = 0
    seen: set[str] = set()
    for item in result.questions[:count]:
        block = by_id.get(item.block_id)
        reason = ""
        if block is None:
            reason = "引用了不存在的文档块"
            needs_fix += 1
            continue
        if item.qtype not in QTYPES:
            reason = "题型不合法"
        elif item.qtype == "choice" and (len(item.options) < 2 or item.answer not in item.options):
            reason = "选择题答案不在有效选项中"
        elif item.evidence_quote.strip() not in block["text"]:
            reason = "证据不是对应文档块的连续原文"
        if not item.stem.strip() or not item.answer.strip():
            reason = "题面或答案为空"
        dedupe = _dedupe_hash(item.stem, item.answer)
        if dedupe in seen:
            reason = "本次生成内容重复"
            duplicates += 1
        seen.add(dedupe)
        existing = session.exec(select(Question).where(
            Question.owner_id == run.owner_id, Question.bank_id == params.get("bank_id"),
            Question.stem == item.stem, Question.answer == item.answer)).first()
        if existing is not None:
            reason = f"题库中已存在相似题目（#{existing.id}）"
            duplicates += 1
        locator = {**block["locator"], "block_id": block["id"]}
        source = f"{_source_text(block)}"
        question = {
            "stem": item.stem, "answer": item.answer, "qtype": item.qtype,
            "options": item.options, "explanation": item.explanation,
            "source": source, "tags": item.tags, "difficulty": item.difficulty,
        }
        candidate = AgentGenerationCandidate(
            run_id=run.id, owner_id=run.owner_id, document_version_id=version.id,
            block_id=block["id"], bank_id=params.get("bank_id"),
            question=json.dumps(question, ensure_ascii=False), evidence_quote=item.evidence_quote,
            locator=json.dumps(locator, ensure_ascii=False), dedupe_hash=dedupe,
            duplicate_reason=reason, status="needs_fix" if reason else "draft",
        )
        session.add(candidate)
        session.flush()
        created.append(candidate.id)
        if reason:
            needs_fix += 1
    if not created:
        raise ModelError("模型没有生成可用的候选题，请重试或补充更具体的文档")
    report = {"created": len(created), "needs_fix": needs_fix, "duplicates": duplicates}
    run.result = json.dumps({**params, "candidates": created, "report": report}, ensure_ascii=False)
    session.add(run)
    message = service.append_message(session, run, role="assistant", parts=[
        {"type": "text", "text": f"已根据文档生成 {len(created)} 道候选面试题，请到任务中心审核证据后再接受入队。"},
    ])
    events.record_event(session, run.id, "generation.completed", report)
    return {"message_id": message.id, "intent": "generate_questions", "route_error": "",
            "side_effects": [], "artifacts": [], "stop_reason": "",
            "candidates": created, "report": report}


def candidate_out(candidate: AgentGenerationCandidate) -> dict:
    return {"id": candidate.id, "run_id": candidate.run_id, "document_version_id": candidate.document_version_id,
            "block_id": candidate.block_id, "bank_id": candidate.bank_id,
            "question": json.loads(candidate.question), "evidence_quote": candidate.evidence_quote,
            "locator": json.loads(candidate.locator or "{}"), "duplicate_reason": candidate.duplicate_reason,
            "status": candidate.status, "accepted_question_id": candidate.accepted_question_id,
            "created_at": candidate.created_at, "updated_at": candidate.updated_at}


def list_candidates(session: Session, owner_id: int, run_id: int | None = None,
                    status: str | None = None) -> list[dict]:
    stmt = select(AgentGenerationCandidate).where(AgentGenerationCandidate.owner_id == owner_id)
    if run_id is not None:
        stmt = stmt.where(AgentGenerationCandidate.run_id == run_id)
    if status is not None:
        stmt = stmt.where(AgentGenerationCandidate.status == status)
    rows = session.exec(stmt.order_by(AgentGenerationCandidate.id)).all()
    return [candidate_out(row) for row in rows]


def owned_candidate(session: Session, owner_id: int, candidate_id: int) -> AgentGenerationCandidate:
    candidate = session.get(AgentGenerationCandidate, candidate_id)
    if candidate is None or candidate.owner_id != owner_id:
        raise ModelError(f"候选题不存在或不属于当前账号：{candidate_id}")
    return candidate


def edit_candidate(session: Session, owner_id: int, candidate_id: int, payload: dict) -> dict:
    candidate = owned_candidate(session, owner_id, candidate_id)
    if candidate.status in {"accepted", "rejected"}:
        raise ModelError("已接受或已拒绝的候选不能再次编辑")
    question = json.loads(candidate.question)
    for field in ("stem", "answer", "qtype", "options", "explanation", "source", "tags", "difficulty", "evidence_quote"):
        if field in payload:
            question[field] = payload[field]
    candidate.question = json.dumps(question, ensure_ascii=False)
    if "evidence_quote" in payload:
        candidate.evidence_quote = str(payload["evidence_quote"])
    candidate.dedupe_hash = _dedupe_hash(question["stem"], question["answer"])
    block = session.get(AgentDocumentBlock, candidate.block_id)
    reason = ""
    if question["qtype"] not in QTYPES:
        reason = "题型不合法"
    elif question["qtype"] == "choice" and (len(question["options"]) < 2 or question["answer"] not in question["options"]):
        reason = "选择题答案不在有效选项中"
    elif block is None or candidate.evidence_quote.strip() not in block.text:
        reason = "证据不是对应文档块的连续原文"
    if not question["stem"].strip() or not question["answer"].strip() or not question["source"].strip():
        reason = "题面、答案和来源不能为空"
    candidate.duplicate_reason = reason
    candidate.status = "needs_fix" if reason else "draft"
    candidate.updated_at = utcnow()
    session.add(candidate)
    session.commit()
    return candidate_out(candidate)


def accept_candidate(session: Session, owner_id: int, candidate_id: int) -> dict:
    candidate = owned_candidate(session, owner_id, candidate_id)
    if candidate.status != "draft":
        raise ModelError("只有校验通过的候选才能接受；请先编辑修正证据或重复项")
    payload = QuestionCreate.model_validate({**json.loads(candidate.question), "status": "pending",
                                            "bank_id": candidate.bank_id})
    question = add_question(session, owner_id, payload)
    candidate.status = "accepted"
    candidate.accepted_question_id = question["id"]
    candidate.updated_at = utcnow()
    session.add(candidate)
    session.commit()
    events.record_event(session, candidate.run_id, "candidate.accepted",
                        {"candidate_id": candidate.id, "question_id": question["id"]})
    return {"candidate": candidate_out(candidate), "question": question}


def reject_candidate(session: Session, owner_id: int, candidate_id: int) -> dict:
    candidate = owned_candidate(session, owner_id, candidate_id)
    if candidate.status == "accepted":
        raise ModelError("已接受的候选不能拒绝")
    candidate.status = "rejected"
    candidate.updated_at = utcnow()
    session.add(candidate)
    session.commit()
    return candidate_out(candidate)
