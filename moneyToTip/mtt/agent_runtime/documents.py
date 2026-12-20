"""文档上传、格式解析与可定位内容块。

首版聚焦可验证的小文件闭环：Markdown/TXT/PDF/DOCX。原始文件放 artifact，
解析版本和块落 Postgres；模型只能看到带 locator 的文本，不能看到存储路径或凭证。
"""

import hashlib
import json
import re
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from sqlmodel import Session, select

from mtt.agent_runtime import artifacts
from mtt.agent_runtime.documents_models import (
    AgentDocument,
    AgentDocumentBlock,
    AgentDocumentVersion,
)
from mtt.agent_runtime.models import AgentArtifact
from mtt.corpus.models import Question
from mtt.timeutil import utcnow
from mtt.textutil import sanitize_text

SUPPORTED_SUFFIXES = {".md", ".markdown", ".txt", ".pdf", ".docx"}
MAX_PDF_PAGES = 100
MAX_DOCX_EXPANDED_BYTES = 20 * 1024 * 1024
MAX_BLOCK_CHARS = 8000


class DocumentError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ParsedBlock:
    kind: str
    text: str
    heading_path: list[str]
    locator: dict


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _text_blocks(text: str, *, source_format: str) -> list[ParsedBlock]:
    blocks: list[ParsedBlock] = []
    headings: list[str] = []
    buffer: list[str] = []
    start = 1
    in_code = False

    def flush(end: int) -> None:
        nonlocal buffer, start
        content = "\n".join(buffer).strip()
        if content:
            kind = "code" if in_code else "paragraph"
            locator = {"line_start": start, "line_end": end,
                       "heading_path": headings.copy()}
            for index in range(0, len(content), MAX_BLOCK_CHARS):
                blocks.append(ParsedBlock(kind, content[index:index + MAX_BLOCK_CHARS],
                                          headings.copy(), {**locator, "format": source_format}))
        buffer = []

    for number, line in enumerate(text.splitlines(), 1):
        if line.strip().startswith("```"):
            flush(number - 1)
            in_code = not in_code
            start = number
            continue
        heading = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if heading and not in_code:
            flush(number - 1)
            level = len(heading.group(1))
            headings = headings[:level - 1] + [heading.group(2)]
            blocks.append(ParsedBlock("heading", heading.group(2), headings.copy(),
                                      {"line_start": number, "line_end": number,
                                       "heading_path": headings.copy(), "format": source_format}))
            start = number + 1
            continue
        if not buffer:
            start = number
        buffer.append(line)
    flush(len(text.splitlines()))
    return blocks


def _pdf_blocks(content: bytes) -> tuple[list[ParsedBlock], dict]:
    from pypdf import PdfReader

    try:
        reader = PdfReader(BytesIO(content), strict=False)
    except Exception as exc:  # noqa: BLE001
        raise DocumentError("invalid_document", f"PDF 无法解析：{str(exc)[:160]}") from exc
    if len(reader.pages) > MAX_PDF_PAGES:
        raise DocumentError("document_too_large", f"PDF 最多支持 {MAX_PDF_PAGES} 页")
    blocks: list[ParsedBlock] = []
    empty_pages: list[int] = []
    for index, page in enumerate(reader.pages, 1):
        text = (page.extract_text() or "").strip()
        if len(text) < 20:
            empty_pages.append(index)
        for paragraph in re.split(r"\n\s*\n", text):
            paragraph = paragraph.strip()
            if paragraph:
                blocks.append(ParsedBlock("paragraph", paragraph[:MAX_BLOCK_CHARS], [],
                                          {"page": index, "format": "pdf"}))
    report = {"pages": len(reader.pages), "empty_or_image_pages": empty_pages,
              "needs_ocr": len(empty_pages) == len(reader.pages)}
    return blocks, report


def _docx_blocks(content: bytes) -> list[ParsedBlock]:
    from docx import Document

    try:
        with zipfile.ZipFile(BytesIO(content)) as archive:
            expanded = sum(item.file_size for item in archive.infolist())
            if expanded > MAX_DOCX_EXPANDED_BYTES or expanded > max(1, len(content)) * 100:
                raise DocumentError("document_too_large", "DOCX 展开后超过安全限制")
        document = Document(BytesIO(content))
    except DocumentError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise DocumentError("invalid_document", f"DOCX 无法解析：{str(exc)[:160]}") from exc
    blocks: list[ParsedBlock] = []
    headings: list[str] = []
    for index, paragraph in enumerate(document.paragraphs, 1):
        text = paragraph.text.strip()
        if not text:
            continue
        style = paragraph.style.name if paragraph.style is not None else ""
        if style.startswith("Heading"):
            try:
                level = int(style.rsplit(" ", 1)[-1])
            except ValueError:
                level = 1
            headings = headings[:level - 1] + [text]
            kind = "heading"
        else:
            kind = "paragraph"
        blocks.append(ParsedBlock(kind, text[:MAX_BLOCK_CHARS], headings.copy(),
                                  {"paragraph": index, "heading_path": headings.copy(), "format": "docx"}))
    for table_index, table in enumerate(document.tables, 1):
        for row_index, row in enumerate(table.rows, 1):
            text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
            if text:
                blocks.append(ParsedBlock("table", text[:MAX_BLOCK_CHARS], headings.copy(),
                                          {"table": table_index, "row": row_index, "format": "docx"}))
    return blocks


def create_document(session: Session, owner_id: int, artifact: AgentArtifact, *, title: str) -> tuple[AgentDocument, AgentDocumentVersion]:
    meta = json.loads(artifact.meta or "{}")
    filename = str(meta.get("filename") or title or artifact.mime)
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise DocumentError("unsupported_format", "只支持 Markdown、TXT、PDF、DOCX")
    content = artifacts.read_bytes(artifact)
    quality: dict = {}
    if suffix == ".pdf":
        blocks, quality = _pdf_blocks(content)
        parser = "pypdf"
    elif suffix == ".docx":
        blocks = _docx_blocks(content)
        parser = "python-docx"
    else:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise DocumentError("invalid_encoding", "文本文件必须使用 UTF-8 编码") from exc
        blocks = _text_blocks(text, source_format="markdown" if suffix in {".md", ".markdown"} else "text")
        parser = "structure-text"
    quality["nul_escaped"] = sum(block.text.count("\x00") for block in blocks)
    document = AgentDocument(owner_id=owner_id, raw_artifact_id=artifact.id, title=title or filename, mime=artifact.mime)
    session.add(document)
    session.flush()
    status = "needs_ocr" if quality.get("needs_ocr") else "ready"
    version = AgentDocumentVersion(document_id=document.id, parser_name=parser,
                                   status=status, quality_report=json.dumps(quality, ensure_ascii=False))
    session.add(version)
    session.flush()
    for ordinal, block in enumerate(blocks):
        session.add(AgentDocumentBlock(
            document_version_id=version.id, ordinal=ordinal, kind=block.kind, text=sanitize_text(block.text),
            heading_path=json.dumps(block.heading_path, ensure_ascii=False),
            locator=json.dumps(block.locator, ensure_ascii=False), content_hash=_hash(block.text),
        ))
    document.current_version_id = version.id
    document.updated_at = utcnow()
    session.add(document)
    session.commit()
    session.refresh(document)
    session.refresh(version)
    return document, version


def owned_document(session: Session, owner_id: int, document_id: int) -> AgentDocument:
    document = session.get(AgentDocument, document_id)
    if document is None or document.owner_id != owner_id:
        raise DocumentError("not_found", f"文档不存在或不属于当前账号：{document_id}")
    return document


def owned_version(session: Session, owner_id: int, version_id: int) -> AgentDocumentVersion:
    version = session.get(AgentDocumentVersion, version_id)
    if version is None:
        raise DocumentError("not_found", f"文档版本不存在：{version_id}")
    owned_document(session, owner_id, version.document_id)
    return version


def document_out(session: Session, document: AgentDocument) -> dict:
    version = session.get(AgentDocumentVersion, document.current_version_id) if document.current_version_id else None
    block_count = 0
    if version is not None:
        block_count = len(session.exec(select(AgentDocumentBlock).where(
            AgentDocumentBlock.document_version_id == version.id)).all())
    return {"id": document.id, "title": document.title, "mime": document.mime,
            "raw_artifact_id": document.raw_artifact_id, "current_version_id": document.current_version_id,
            "status": version.status if version else "queued", "block_count": block_count,
            "quality_report": json.loads(version.quality_report or "{}") if version else {},
            "created_at": document.created_at, "updated_at": document.updated_at}


def list_documents(session: Session, owner_id: int) -> list[dict]:
    rows = session.exec(select(AgentDocument).where(AgentDocument.owner_id == owner_id)
                        .order_by(AgentDocument.id.desc()).limit(50)).all()
    return [document_out(session, row) for row in rows]


def list_blocks(session: Session, owner_id: int, version_id: int) -> list[dict]:
    owned_version(session, owner_id, version_id)
    rows = session.exec(select(AgentDocumentBlock).where(
        AgentDocumentBlock.document_version_id == version_id).order_by(AgentDocumentBlock.ordinal)).all()
    return [{"id": row.id, "ordinal": row.ordinal, "kind": row.kind, "text": row.text,
             "heading_path": json.loads(row.heading_path or "[]"),
             "locator": json.loads(row.locator or "{}"), "content_hash": row.content_hash} for row in rows]


def duplicate_question_ids(session: Session, owner_id: int, bank_id: int | None,
                           stem: str, answer: str) -> list[int]:
    rows = session.exec(select(Question.id).where(
        Question.owner_id == owner_id, Question.bank_id == bank_id,
        Question.stem == stem, Question.answer == answer)).all()
    return list(rows)
