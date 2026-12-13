"""文件输入：解释对象坐标、读取并校验内容、落解析状态。

快照构建只信任"版本记录 + 对象内容"这一对证据：

- 读前 / 读后都复核知识库、文档、版本仍然存活且互相一致（删除并发窗口）；
- 对象字节的 SHA-256 必须等于版本记录中的摘要（防止对象被替换）；
- 解析结果只落 ``parse_status``；needs_review 的文件不进入快照清单。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import PurePosixPath

from sqlalchemy import update
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.core.errors import AppError
from app.db.kb_state import bump_data_revision
from app.db.models import KbCollection, KbDocument, KbDocumentVersion
from app.parsers.intake import load_upload
from app.storage import parse_object_uri

PARSE_SUCCEEDED = "succeeded"
PARSE_NEEDS_REVIEW = "needs_review"
PARSE_FAILED = "failed"


@dataclass(frozen=True)
class VersionFile:
    """一个文档版本及其对象坐标：读取与校验都以此为准。"""

    kb_id: int
    document_id: int
    doc_version_id: int
    title: str
    storage_uri: str
    digest: bytes

    def filename(self, settings: Settings) -> str:
        """用解码后的对象原文件名确定扩展名，保留数据库标题作为解析标题。"""
        key = parse_object_uri(self.storage_uri, bucket=settings.minio_bucket)
        return f"{self.title}{PurePosixPath(key).suffix}"


def assert_live_version(session_factory: sessionmaker, target: VersionFile) -> None:
    """检查删除状态与清单是否仍对应同一版本。"""
    with session_factory() as session:
        kb = session.get(KbCollection, target.kb_id)
        document = session.get(KbDocument, target.document_id)
        version = session.get(KbDocumentVersion, target.doc_version_id)
    if not _is_live(target, kb, document, version):
        raise AppError("文件已删除或版本已变化", code="document_changed", status_code=409)


def load_verified(session_factory: sessionmaker, settings: Settings, target: VersionFile) -> bytes:
    """读取对象并校验摘要；读取前后都确认版本仍然有效。"""
    assert_live_version(session_factory, target)
    payload = load_upload(target.storage_uri, settings)
    if len(target.digest) != 32 or hashlib.sha256(payload).digest() != target.digest:
        raise AppError("文件内容与版本摘要不一致", code="file_digest_mismatch", status_code=409)
    assert_live_version(session_factory, target)
    return payload


def mark_parse_status(session_factory: sessionmaker, doc_version_id: int, status: str) -> None:
    """条件更新解析状态；状态真的变化时才递增 data_revision。"""
    with session_factory() as session:
        # 条件更新在行锁下判断是否真的变化，避免并发重复解析重复递增。
        kb_id = session.execute(
            update(KbDocumentVersion)
            .where(
                KbDocumentVersion.id == doc_version_id,
                KbDocumentVersion.parse_status != status,
            )
            .values(parse_status=status)
            .returning(KbDocumentVersion.kb_id)
        ).scalar_one_or_none()
        if kb_id is not None:
            bump_data_revision(session, kb_id)
        session.commit()


def _is_live(
    target: VersionFile,
    kb: KbCollection | None,
    document: KbDocument | None,
    version: KbDocumentVersion | None,
) -> bool:
    """知识库、文档、版本都仍存活，且版本记录仍指向同一个对象与摘要。"""
    if kb is None or kb.deleted_at is not None:
        return False
    if document is None or document.deleted_at is not None or document.kb_id != target.kb_id:
        return False
    if (
        version is None
        or version.kb_id != target.kb_id
        or version.document_id != target.document_id
    ):
        return False
    return version.storage_uri == target.storage_uri and version.file_sha256 == target.digest
