"""快照清理：过期快照的清除，以及整库删除的原子预检。

- 活跃快照与构建中快照都保留：构建中快照可能属于失租 worker，只能保留并等待
  核查，不能仅凭时间删除；
- 整库删除先做原子预检：全部版本都有 ready 屏障且无活动引用才统一清除。
"""

from __future__ import annotations

from sqlalchemy import delete, select, update
from sqlalchemy.orm import sessionmaker

from app.db.locks import lock_kb
from app.db.models import KbChunk, KbDocument, KbDocumentVersion, KbEmbedding, KbIndex
from app.indexing.purge_checks import (
    CleanupDeferred,
    has_active_work,
    lock_ready_guard,
    pending_version_jobs,
    require_cleanup_database,
)


def preflight_whole_kb(
    session_factory: sessionmaker, kb_id: int, cutoff
) -> tuple[str, list[int], list[int]]:
    """整库删除的原子预检，返回 (mode, version_ids, legacy_ids)。

    mode 为 "legacy"（存在缺屏障版本，整库内容必须原样保留）或
    "purge"（全部版本都有 ready 屏障且无活动引用，可统一清除）。
    屏障处于 writing、URI 冲突或仍有未完成任务时抛错（不确定，勿清理）。
    """
    with session_factory() as session:
        require_cleanup_database(session)
        rows = session.execute(
            select(KbDocumentVersion.id, KbDocumentVersion.storage_uri)
            .where(KbDocumentVersion.kb_id == kb_id)
            .order_by(KbDocumentVersion.id)
        ).all()
        version_ids = [row[0] for row in rows]
        legacy_ids = [
            version_id
            for version_id, uri in rows
            if lock_ready_guard(session, uri)[1] is None
        ]
        if has_active_work(session, kb_id) or pending_version_jobs(session, version_ids):
            raise CleanupDeferred("知识库仍有未完成的索引或清理引用任务")
        kb = lock_kb(session, kb_id)
        if kb is None or kb.deleted_at is None or kb.deleted_at >= cutoff:
            raise CleanupDeferred("知识库删除状态在预检期间改变，重新调度清理")
        return ("legacy" if legacy_ids else "purge"), version_ids, legacy_ids


def remove_stale_snapshots(
    session_factory: sessionmaker, kb_id: int, cutoff, counts: dict, *, whole: bool
) -> bool:
    """清除快照及块向量；返回知识库是否仍有未完成的索引任务。

    whole=True 用于整库清除：连同活跃快照一起删除，并把全部文档失效；
    调用方必须先通过 preflight_whole_kb。
    """
    with session_factory() as session:
        require_cleanup_database(session)
        kb = lock_kb(session, kb_id)
        if kb is None:
            return False
        if has_active_work(session, kb_id):
            return True
        if whole:
            _invalidate_documents(session, kb_id, kb.deleted_at)
        building_ids, removable_ids = _split_indexes(session, kb, kb_id, cutoff, whole)
        counts["indexes_retained"] += len(building_ids)
        chunk_ids = _drop_indexes(session, removable_ids)
        if kb.active_index_id in removable_ids:
            kb.active_index_id = None
        if whole or removable_ids:
            session.commit()
            counts["indexes_removed"] += len(removable_ids)
            counts["chunks_removed"] += len(chunk_ids)
        return False


def _invalidate_documents(session, kb_id: int, deleted_at) -> None:
    # 快照构建按文档 deleted_at 固定清单，即使 KB 已删除也会查活文档。
    # 清理索引前先使整库文档失效，避免构建在删除旧快照与版本之间
    # 固定到旧版本；该变更与索引删除在同一事务提交。
    session.execute(
        update(KbDocument)
        .where(KbDocument.kb_id == kb_id, KbDocument.deleted_at.is_(None))
        .values(deleted_at=deleted_at)
        .execution_options(synchronize_session=False)
    )


def _split_indexes(
    session, kb, kb_id: int, cutoff, whole: bool
) -> tuple[list[int], list[int]]:
    """返回 (保留的构建中快照, 待删除的快照)；待删除的行在此加锁。"""
    eligible = select(KbIndex.id).where(KbIndex.kb_id == kb_id)
    if not whole:
        eligible = eligible.where(KbIndex.created_at < cutoff)
        if kb.active_index_id is not None:
            eligible = eligible.where(KbIndex.id != kb.active_index_id)
    # building 可能仍由失去租约的 worker 使用；不能仅凭时间删除。
    building_ids = list(session.execute(
        eligible.where(KbIndex.status == "building")
    ).scalars())
    # 锁住目标行，同时持有 KB 锁，避免并发发布把快照切换成 active
    # 后仍由旧判断删除；活跃构建快照单独保留。
    removable_ids = list(session.execute(
        eligible.where(KbIndex.status != "building").with_for_update()
    ).scalars())
    return building_ids, removable_ids


def _drop_indexes(session, index_ids: list[int]) -> list[int]:
    """删除快照及其块与向量，返回被删除的块 ID。"""
    if not index_ids:
        return []
    chunk_ids: list[int] = list(session.execute(
        select(KbChunk.id).where(KbChunk.index_id.in_(index_ids))
    ).scalars())
    if chunk_ids:
        session.execute(delete(KbEmbedding).where(KbEmbedding.chunk_id.in_(chunk_ids)))
        session.execute(delete(KbChunk).where(KbChunk.id.in_(chunk_ids)))
    session.execute(delete(KbIndex).where(KbIndex.id.in_(index_ids)))
    return chunk_ids
