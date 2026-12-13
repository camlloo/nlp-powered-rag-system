"""快照清单：固定这次构建包含哪些文件版本，并创建快照行。

清单一旦固定就不再接受新变化：创建快照行与发布时都会锁定知识库行复核修订号，
修订号变化或知识库已删除则清单失效（RevisionChanged）。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.db.locks import lock_kb
from app.db.models import KbCollection, KbDocument, KbDocumentVersion, KbIndex
from app.indexing.file_input import PARSE_SUCCEEDED, VersionFile
from app.nlp.pipeline import pipeline_version


class RevisionChanged(Exception):
    """快照已失效或被替代，不能发布。"""


@dataclass
class FileUnit:
    """清单中的一个文件版本：解析与切块的输入，含块级权限冗余列。"""

    file: VersionFile
    filename: str
    uploader_user_id: int = 1
    visibility: str = "public"
    org_tag_id: int | None = None


@dataclass(frozen=True)
class Manifest:
    """固定下来的快照输入：文件清单及其对应的修订号。"""

    revision: int
    acl_revision: int
    units: list[FileUnit]


def is_stale(kb: KbCollection | None, revision: int, acl_revision: int) -> bool:
    """清单固定之后，知识库被删除或修订号已变化。"""
    if kb is None or kb.deleted_at is not None:
        return True
    return kb.data_revision != revision or kb.acl_revision != acl_revision


def freeze_manifest(session_factory: sessionmaker, kb_id: int, settings: Settings) -> Manifest:
    """读取并固定清单：仅当前版本、未删除且解析成功的文件进入快照。"""
    with session_factory() as session:
        kb = session.get(KbCollection, kb_id)
        rows = session.execute(_file_versions(kb_id)).all()
        return Manifest(
            revision=kb.data_revision,
            acl_revision=kb.acl_revision,
            units=[_file_unit(version, document, kb_id, settings) for version, document in rows],
        )


def create_index_row(
    session_factory: sessionmaker,
    settings: Settings,
    kb_id: int,
    manifest: Manifest,
    tenant_id: int,
) -> int:
    """为这份清单创建 building 状态的快照行，返回快照 ID。"""
    with session_factory() as session:
        kb = lock_kb(session, kb_id)
        if is_stale(kb, manifest.revision, manifest.acl_revision):
            raise RevisionChanged(f"kb={kb_id} 构建清单已失效")
        # 放弃同知识库遗留的 building 快照；building 不参与检索。
        session.execute(
            update(KbIndex)
            .where(KbIndex.kb_id == kb_id, KbIndex.status == "building")
            .values(status="superseded")
        )
        index = _new_index(kb_id, manifest, tenant_id, settings)
        session.add(index)
        session.commit()
        return index.id


def _file_versions(kb_id: int):
    return (
        select(KbDocumentVersion, KbDocument)
        .join(KbDocument, KbDocument.id == KbDocumentVersion.document_id)
        .where(
            KbDocumentVersion.kb_id == kb_id,
            KbDocument.deleted_at.is_(None),
            KbDocumentVersion.version_no == KbDocument.current_version_no,
            KbDocumentVersion.parse_status == PARSE_SUCCEEDED,
        )
        .order_by(KbDocumentVersion.id)
    )


def _file_unit(
    version: KbDocumentVersion, document: KbDocument, kb_id: int, settings: Settings
) -> FileUnit:
    target = VersionFile(
        kb_id=kb_id,
        document_id=version.document_id,
        doc_version_id=version.id,
        title=version.title,
        storage_uri=version.storage_uri,
        digest=bytes(version.file_sha256),
    )
    return FileUnit(
        file=target,
        filename=target.filename(settings),
        uploader_user_id=document.uploader_user_id,
        visibility=document.visibility,
        org_tag_id=document.org_tag_id,
    )


def _new_index(kb_id: int, manifest: Manifest, tenant_id: int, settings: Settings) -> KbIndex:
    return KbIndex(
        kb_id=kb_id,
        source_revision=manifest.revision,
        status="building",
        embedding_model=settings.embedding_model,
        embedding_dim=settings.embedding_dim,
        pipeline_version=pipeline_version(settings),
        config_json={
            "chunk_max_chars": settings.chunk_max_chars,
            "chunk_overlap_chars": settings.chunk_overlap_chars,
            "vector_backend": settings.vector_backend,
            "tenant_id": tenant_id,
        },
        manifest_json={"files": [unit.file.doc_version_id for unit in manifest.units]},
    )
