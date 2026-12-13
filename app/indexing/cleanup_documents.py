"""文档与整库清理流程：先清版本（对象 + 元数据），再删无版本的文档行。

先清理不再被快照引用的版本，再删除无版本的文档行；任一目标不确定即记入
deferred，由 raise_deferred 汇总抛出，绝不报告成功。
"""

from __future__ import annotations

import logging

from sqlalchemy import delete, select

from app.core.config import Settings
from app.db.locks import lock_document, lock_kb
from app.db.models import KbCollection, KbDocument, KbDocumentVersion
from app.indexing.cleanup_snapshots import preflight_whole_kb, remove_stale_snapshots
from app.indexing.purge import LEGACY, PURGED, purge_version
from app.indexing.purge_checks import (
    CleanupDeferred,
    has_rows,
    is_eligible,
    raise_deferred,
    require_cleanup_database,
)

logger = logging.getLogger(__name__)


def empty_counts() -> dict:
    return {
        "indexes_removed": 0,
        "indexes_retained": 0,
        "chunks_removed": 0,
        "documents_purged": 0,
        "documents_retained": 0,
        "versions_retained": 0,
        "objects_deleted": 0,
    }


def record_version_result(counts: dict, status: str) -> None:
    if status == PURGED:
        counts["objects_deleted"] += 1
    elif status == LEGACY:
        counts["versions_retained"] += 1


def purge_whole_kb(session_factory, settings: Settings, kb_id: int, cutoff, counts: dict) -> None:
    """整库过期：预检通过后统一清除快照、版本、对象与文档。"""
    mode, version_ids = _preflight(session_factory, kb_id, cutoff, counts)
    if mode == "legacy":
        return

    active_work = remove_stale_snapshots(session_factory, kb_id, cutoff, counts, whole=True)
    raise_deferred(_index_blockers(active_work, counts))

    for version_id in version_ids:
        record_version_result(
            counts,
            purge_version(session_factory, settings, version_id=version_id, cutoff=cutoff),
        )
    _drop_empty_documents(
        session_factory, _all_document_ids(session_factory, kb_id), kb_id, cutoff, counts
    )
    counts["kb_retained"] = 1  # tombstone：父行按设计保留，运维另行处置


def purge_expired_documents(
    session_factory, settings: Settings, kb_id: int, cutoff, counts: dict
) -> None:
    """知识库仍存活：清理过期快照与已过保留期的文档版本。"""
    active_work = remove_stale_snapshots(session_factory, kb_id, cutoff, counts, whole=False)
    deferred = _index_blockers(active_work, counts)

    with session_factory() as session:
        require_cleanup_database(session)
        kb = session.get(KbCollection, kb_id)
        if kb is None:
            return
        document_ids, retention_pending = _expired_documents(session, kb, kb_id, cutoff)
    if retention_pending:
        deferred.append(CleanupDeferred("仍有软删除目标在保留期内"))

    for document_id in document_ids:
        _purge_document_versions(
            session_factory, settings, document_id, kb_id, cutoff, counts, deferred
        )
        _count_document(counts, purge_empty_document(session_factory, document_id, kb_id, cutoff))
    raise_deferred(deferred)


def purge_empty_document(session_factory, document_id: int, kb_id: int, cutoff) -> bool:
    """版本清理完后删除文档行；仍有版本则保留。"""
    with session_factory() as session:
        require_cleanup_database(session)
        kb = lock_kb(session, kb_id)
        document = lock_document(session, document_id)
        if not is_eligible(document, kb, cutoff):
            return False
        if has_rows(
            session,
            select(KbDocumentVersion.id).where(KbDocumentVersion.document_id == document_id),
        ):
            return False
        session.execute(delete(KbDocument).where(KbDocument.id == document_id))
        session.commit()
        return True


def document_version_ids(session_factory, document_id: int) -> list[int]:
    with session_factory() as session:
        require_cleanup_database(session)
        return list(
            session.execute(
                select(KbDocumentVersion.id)
                .where(KbDocumentVersion.document_id == document_id)
                .order_by(KbDocumentVersion.id)
            ).scalars()
        )


# ---------------------------------------------------------------- 各步骤


def _preflight(session_factory, kb_id: int, cutoff, counts: dict) -> tuple[str, list[int]]:
    """整库删除预检；存在缺屏障的遗留版本时记数并整库保留。返回 (mode, 版本 ID)。"""
    mode, version_ids, legacy_ids = preflight_whole_kb(session_factory, kb_id, cutoff)
    if mode == "legacy":
        counts["kb_retained"] = 1
        counts["versions_retained"] = len(legacy_ids)
        logger.warning(
            "cleanup kb=%s: %s 个版本缺少持久屏障（迁移前遗留），整库内容原样保留",
            kb_id, len(legacy_ids),
        )
    return mode, version_ids


def _all_document_ids(session_factory, kb_id: int) -> list[int]:
    with session_factory() as session:
        require_cleanup_database(session)
        return list(
            session.execute(
                select(KbDocument.id).where(KbDocument.kb_id == kb_id).order_by(KbDocument.id)
            ).scalars()
        )


def _purge_document_versions(
    session_factory, settings: Settings, document_id: int, kb_id: int, cutoff,
    counts: dict, deferred: list[CleanupDeferred],
) -> None:
    """逐版本清理；单个版本不确定时记入 deferred，继续处理其余版本。"""
    for version_id in document_version_ids(session_factory, document_id):
        try:
            status = purge_version(
                session_factory, settings, version_id=version_id, cutoff=cutoff
            )
        except CleanupDeferred as exc:
            logger.warning("cleanup kb=%s version=%s: %s", kb_id, version_id, exc.message)
            deferred.append(exc)
        else:
            record_version_result(counts, status)


def _drop_empty_documents(session_factory, document_ids, kb_id, cutoff, counts: dict) -> None:
    for document_id in document_ids:
        purged = purge_empty_document(session_factory, document_id, kb_id, cutoff)
        _count_document(counts, purged)


def _count_document(counts: dict, purged: bool) -> None:
    counts["documents_purged" if purged else "documents_retained"] += 1


def _index_blockers(active_work: bool, counts: dict) -> list[CleanupDeferred]:
    """快照清理后仍阻碍报告成功的两类问题。"""
    blockers: list[CleanupDeferred] = []
    if active_work:
        blockers.append(CleanupDeferred("知识库仍有未完成的索引任务"))
    if counts["indexes_retained"]:
        blockers.append(
            CleanupDeferred("存在构建中快照，等待核查或重新调度清理", retryable=False)
        )
    return blockers


def _expired_documents(session, kb, kb_id: int, cutoff) -> tuple[list[int], bool]:
    """(已过保留期的软删除文档 ID, 是否仍有软删除目标在保留期内)。"""
    document_ids = list(
        session.execute(
            select(KbDocument.id)
            .where(
                KbDocument.kb_id == kb_id,
                KbDocument.deleted_at.is_not(None),
                KbDocument.deleted_at < cutoff,
            )
            .order_by(KbDocument.id)
        ).scalars()
    )
    retention_pending = (kb.deleted_at is not None and kb.deleted_at >= cutoff) or has_rows(
        session,
        select(KbDocument.id).where(
            KbDocument.kb_id == kb_id,
            KbDocument.deleted_at.is_not(None),
            KbDocument.deleted_at >= cutoff,
        ),
    )
    return document_ids, retention_pending
