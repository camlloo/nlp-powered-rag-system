"""单个文档版本的物理清理协议：屏障 → 远端 DELETE → 元数据删除 → 释放屏障。

缺屏障（迁移前遗留）一律保守保留，不删除对象。能否安全清除的判定见
purge_checks.py。锁序与上传一致：guard → KB → document → version，
避免与上传事务反向死锁。
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy import delete, select, update

from app.core.config import Settings
from app.db.locks import lock_document, lock_kb
from app.db.models import IngestJob, KbDocumentVersion
from app.db.upload_guard import finish_writing, start_writing
from app.indexing.purge_checks import (
    CleanupDeferred,
    blocking_reference,
    has_active_work,
    is_eligible,
    lock_ready_guard,
    other_versions_share_uri,
    require_cleanup_database,
    require_writing_guard,
)
from app.storage import MinioStorage, parse_object_uri

# purge_version 的结果
PURGED = "purged"  # 远端 DELETE 确认 + 元数据删除 + 屏障释放
METADATA_ONLY = "metadata_only"  # 同 URI 仍有其他版本：只删元数据，保留对象
LEGACY = "legacy"  # 缺屏障：遗留对象，保守保留，无变更
SKIPPED = "skipped"  # 目标已变化：无事可做


@dataclass(frozen=True)
class PurgeTarget:
    """已上屏障、等待远端删除的版本；屏障事务提交后在各步骤之间只读传递。"""

    version_id: int
    document_id: int
    kb_id: int
    uri: str
    uri_hash: str
    token: str
    storage: MinioStorage


def purge_version(session_factory, settings: Settings, *, version_id: int, cutoff) -> str:
    """清理一个版本，返回 PURGED / METADATA_ONLY / LEGACY / SKIPPED；不确定时抛错。"""
    with session_factory() as session:
        require_cleanup_database(session)
        outcome = _arm_barrier(session, settings, version_id, cutoff)
    if not isinstance(outcome, PurgeTarget):
        return outcome  # 无需远端操作：目标已变化、遗留对象，或只删了元数据

    _delete_object(outcome)
    with session_factory() as session:
        require_cleanup_database(session)
        _finish_purge(session, outcome, cutoff)
    return PURGED


# ------------------------------------------------------------ 第一段：上屏障


def _arm_barrier(session, settings: Settings, version_id: int, cutoff) -> PurgeTarget | str:
    """证明可以清除并把屏障置为 writing。

    返回已上屏障的目标，或一个无需远端操作的终态（SKIPPED / LEGACY / METADATA_ONLY）。
    """
    original = session.get(KbDocumentVersion, version_id)
    if original is None:
        return SKIPPED
    uri, document_id, kb_id = original.storage_uri, original.document_id, original.kb_id

    uri_hash, guard = lock_ready_guard(session, uri)
    if guard is None:
        # 迁移前遗留：过去写入历史不可证明，保守保留，不删除、不变更。
        return LEGACY
    version = lock_target(session, version_id, document_id, kb_id, cutoff)
    if version is None:
        return SKIPPED
    if version.storage_uri != uri:
        return SKIPPED  # 已被替换上传改写，旧引用自然作废，新对象不得删除
    _require_idle(session, kb_id, version_id)
    if other_versions_share_uri(session, version_id, uri):
        # 其他版本（可跨知识库）仍引用同一对象：只删本版本元数据。
        # 同 URI 的并发清理受同一 guard 行锁串行化。
        delete_version_metadata(session, version_id)
        session.commit()
        return METADATA_ONLY
    return _enter_writing(session, settings, uri, uri_hash, document_id, kb_id, version_id)


def _require_idle(session, kb_id: int, version_id: int) -> None:
    """有未完成的索引任务、或快照 / 未完成任务仍引用该版本时，本次不能清理。"""
    if has_active_work(session, kb_id):
        raise CleanupDeferred("知识库仍有未完成的索引任务")
    if reason := blocking_reference(session, kb_id, version_id):
        raise CleanupDeferred(reason)


def _enter_writing(
    session, settings: Settings, uri: str, uri_hash: str, document_id: int, kb_id: int,
    version_id: int,
) -> PurgeTarget:
    storage = _require_deletable_storage(uri, settings)
    token = uuid4().hex
    start_writing(session, uri_hash, token)
    try:
        # 如果提交未确认，绝不发起远程操作；提交即使已成功也会留下屏障。
        session.commit()
    except Exception:
        raise CleanupDeferred("无法确认清理屏障提交；未删除对象，需核查", retryable=False) from None
    return PurgeTarget(version_id, document_id, kb_id, uri, uri_hash, token, storage)


def _require_deletable_storage(uri: str, settings: Settings) -> MinioStorage:
    """确认对象 URI 与存储配置支持安全清理；否则不可自动重试。"""
    try:
        parse_object_uri(uri, bucket=settings.minio_bucket)
        storage = MinioStorage(settings)
        if not storage.safe_mutation_no_retry:
            raise ValueError("unsafe storage transport")
    except CleanupDeferred:
        raise
    except Exception:
        raise CleanupDeferred("对象 URI 或存储配置不支持安全清理，修复配置后可重试") from None
    return storage


# ------------------------------------------------------------ 第二段：删对象


def _delete_object(target: PurgeTarget) -> None:
    try:
        target.storage.delete(target.uri)
    except Exception:
        # DELETE 可能仍在服务端执行，不能解锁、补偿或自动重试。
        raise CleanupDeferred(
            "对象删除结果不确定；保留屏障和版本，需人工核查", retryable=False
        ) from None


# ------------------------------------------------------------ 第三段：收尾


def _finish_purge(session, target: PurgeTarget, cutoff) -> None:
    """复核无误后删除元数据并释放屏障；任一复核不过都保留屏障等待核查。"""
    require_writing_guard(session, target.uri_hash, target.uri, target.token)
    version = lock_target(session, target.version_id, target.document_id, target.kb_id, cutoff)
    if version is None or version.storage_uri != target.uri:
        raise CleanupDeferred("删除后版本状态已改变；保留屏障并核查", retryable=False)
    if blocking_reference(session, target.kb_id, target.version_id) or other_versions_share_uri(
        session, target.version_id, target.uri
    ):
        raise CleanupDeferred("删除后发现新引用；保留屏障及版本并核查", retryable=False)
    delete_version_metadata(session, target.version_id)
    if finish_writing(session, target.uri_hash, target.token) != 1:
        raise CleanupDeferred("清理屏障所有权已改变；保留版本并核查", retryable=False)
    try:
        session.commit()
    except Exception:
        # 事务要么一起完成，要么保留 writing 与版本；不能在此重发 DELETE。
        raise CleanupDeferred("清理提交结果不确定；需核查后重试", retryable=False) from None


# ---------------------------------------------------------------- 锁与元数据


def lock_target(session, version_id: int, document_id: int, kb_id: int, cutoff):
    """按 guard → KB → 文档 → 版本的锁序锁定目标；不再可清理时返回 None。"""
    kb = lock_kb(session, kb_id)
    document = lock_document(session, document_id)
    version = session.execute(
        select(KbDocumentVersion).where(KbDocumentVersion.id == version_id)
        .with_for_update().execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if version is None or not is_eligible(document, kb, cutoff):
        return None
    if version.kb_id != kb_id or version.document_id != document_id:
        raise CleanupDeferred("文档版本归属已改变，保留清理元信息")
    # 整库过期时也逐一使文档失效。新建快照只筛 document.deleted_at，
    # 必须在释放 KB 锁前使其不可再次进入清单。
    if document.deleted_at is None and kb.deleted_at is not None and kb.deleted_at < cutoff:
        document.deleted_at = kb.deleted_at
    return version


def delete_version_metadata(session, version_id: int) -> None:
    # 活跃任务不能解引用；已结束的任务保留，但移除可空外键。
    session.execute(
        update(IngestJob).where(IngestJob.doc_version_id == version_id).values(doc_version_id=None)
    )
    session.execute(delete(KbDocumentVersion).where(KbDocumentVersion.id == version_id))
