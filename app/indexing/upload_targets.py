"""上传目标校验：锁定知识库、同库同名替换、跨库共享同一对象 key。

对象 key 以（日期, 用户, 文件名）为粒度：同用户同日向不同库上传同名文件
会指向同一 URI。若放任替换，会静默软删其他库的文档（历史数据丢失），
因此上传入口对跨库共享 fail closed；同库内的同名替换则保留语义：
软删旧文档、递增修订号并登记 reindex。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import Conflict
from app.db.models import KbCollection, KbDocument, KbDocumentVersion


def lock_live_kb(session: Session, kb_id: int) -> None:
    """与知识库删除串行复核目标库；不存在或已删除即拒绝继续。"""
    row = session.execute(
        select(KbCollection.id, KbCollection.deleted_at)
        .where(KbCollection.id == kb_id)
        .with_for_update()
    ).one_or_none()
    if row is None or row[1] is not None:
        raise Conflict("知识库不存在或已删除，无法继续上传")


def replacement_document_ids(session: Session, uri: str, kb_id: int) -> list[int]:
    """目标知识库内，按固定顺序锁定共用该 URI 的活文档（同库同名替换语义）。

    跨库共用 URI 的情况已在上传入口以 409 fail-closed 拒绝，此处不触碰其他库。
    """
    return list(
        session.execute(
            select(KbDocument.id)
            .where(
                KbDocument.id.in_(
                    select(KbDocumentVersion.document_id).where(
                        KbDocumentVersion.storage_uri == uri
                    )
                ),
                KbDocument.deleted_at.is_(None),
                KbDocument.kb_id == kb_id,
            )
            .order_by(KbDocument.id)
            .with_for_update()
        ).scalars().all()
    )


def foreign_kb_ids_using_uri(session: Session, uri: str, kb_id: int) -> list[int]:
    """仍持有该 URI 活文档的其他知识库 ID（升序）。"""
    return sorted(set(session.execute(
        select(KbDocument.kb_id)
        .where(
            KbDocument.id.in_(
                select(KbDocumentVersion.document_id).where(
                    KbDocumentVersion.storage_uri == uri
                )
            ),
            KbDocument.deleted_at.is_(None),
            KbDocument.kb_id != kb_id,
        )
    ).scalars().all()))
