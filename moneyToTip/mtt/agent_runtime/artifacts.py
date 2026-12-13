"""产物存储：二进制内容放 mt-data 下按用户隔离的目录，数据库只存 key、大小与校验和（设计 §10）。

读取时重新校验 sha256 与大小，文件被篡改或损坏时拒绝返回。
"""

import hashlib
import json
import re
from pathlib import Path

from sqlmodel import Session, select

from mtt.agent_runtime.models import AgentArtifact
from mtt.config import settings

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def max_upload_bytes() -> int:
    return settings.agent_document_max_upload_bytes


class ArtifactError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def safe_filename(filename: str) -> str:
    """只保留文件名部分，去掉路径分隔符、前导点和非法字符。"""
    name = _UNSAFE.sub("_", Path(filename or "").name).lstrip("._")
    return (name or "artifact")[:120]


def path_for(artifact: AgentArtifact, *, data_dir: str | None = None) -> Path:
    return Path(data_dir or settings.data_dir) / artifact.storage_key


def store(session: Session, owner_id: int, *, type: str, filename: str, content: bytes,
          mime: str = "application/octet-stream", meta: dict | None = None,
          data_dir: str | None = None) -> AgentArtifact:
    artifact = AgentArtifact(
        owner_id=owner_id, type=type, storage_key="", mime=mime, size=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
        meta=json.dumps({**(meta or {}), "filename": safe_filename(filename)}, ensure_ascii=False),
    )
    session.add(artifact)
    session.flush()
    relative = Path("artifacts") / str(owner_id) / str(artifact.id) / safe_filename(filename)
    target = Path(data_dir or settings.data_dir) / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    artifact.storage_key = str(relative)
    session.commit()
    session.refresh(artifact)
    return artifact


def read_bytes(artifact: AgentArtifact, *, data_dir: str | None = None) -> bytes:
    try:
        content = path_for(artifact, data_dir=data_dir).read_bytes()
    except OSError as exc:
        raise ArtifactError("artifact_missing", f"产物文件不存在：{artifact.storage_key}") from exc
    if len(content) != artifact.size or hashlib.sha256(content).hexdigest() != artifact.sha256:
        raise ArtifactError("artifact_corrupted", f"产物校验失败：{artifact.storage_key}")
    return content


def get_artifact(session: Session, owner_id: int, artifact_id: int) -> AgentArtifact:
    artifact = session.get(AgentArtifact, artifact_id)
    if artifact is None or artifact.owner_id != owner_id:
        raise ArtifactError("not_found", f"产物不存在或不属于当前账号：{artifact_id}")
    return artifact


def list_artifacts(session: Session, owner_id: int, *, type: str | None = None) -> list[AgentArtifact]:
    stmt = select(AgentArtifact).where(AgentArtifact.owner_id == owner_id)
    if type is not None:
        stmt = stmt.where(AgentArtifact.type == type)
    return list(session.exec(stmt.order_by(AgentArtifact.id.desc())).all())
