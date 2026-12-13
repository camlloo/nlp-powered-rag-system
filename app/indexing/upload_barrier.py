"""对象写入屏障：在动对象存储之前，先把"我要写这个 key"持久化并提交。

进入 writing 的事务必须先提交，保证任何远端写都发生在"屏障已持久化"之后。
锁序与清理一致：屏障 → 知识库 → 文档。
"""

from __future__ import annotations

from sqlalchemy import func, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, Conflict
from app.db.kb_state import bump_data_revision
from app.db.models import KbDocument
from app.db.upload_guard import ensure_guard_row, lock_guard, start_writing
from app.indexing.jobs import enqueue_job
from app.indexing.upload_request import UploadCommand, UploadPlan
from app.indexing.upload_targets import (
    foreign_kb_ids_using_uri,
    lock_live_kb,
    replacement_document_ids,
)
from app.storage import MinioStorage, StorageError


def require_safe_storage(settings: Settings) -> MinioStorage:
    """构造客户端不发网络请求；配置不可用、或 SDK 不能保证写删不自动重试时拒绝。"""
    try:
        storage = MinioStorage(settings)
    except StorageError:
        raise AppError("对象存储配置不可用", status_code=503, retryable=False) from None
    # 若 SDK 隐藏重试超时的 DELETE，第一次请求可能迟到并删除后续 PUT。
    if not storage.safe_mutation_no_retry:
        raise AppError(
            "对象存储未保证禁用写入自动重试，暂不支持安全上传",
            status_code=503,
            retryable=False,
        )
    return storage


def commit_write_barrier(
    session: Session, command: UploadCommand, plan: UploadPlan
) -> MinioStorage:
    """占住对象屏障并提交：屏障先持久化，之后才允许远端写。"""
    # 构造客户端不发网络请求；配置失败则回滚未提交的幂等行。
    storage = require_safe_storage(command.settings)
    _require_ready_guard(session, plan)
    # 持住屏障后复核目标知识库：删除端点同样原子更新，二者串行。
    lock_live_kb(session, command.kb.id)
    _require_no_foreign_kb(session, plan.uri, command.kb.id)
    start_writing(session, plan.uri_hash, plan.token)
    # 同库内替换语义保留：共用此 URI 的本库旧版本会被改写（固定 ID 顺序加锁）。
    retire_replaced_documents(session, plan.uri, command.kb.id)
    # 此提交必须成功返回，才能操作对象存储。
    session.commit()
    return storage


def _require_ready_guard(session: Session, plan: UploadPlan) -> None:
    ensure_guard_row(session, uri=plan.uri)
    guard = lock_guard(session, plan.uri_hash)
    if guard is None or guard["uri"] != plan.uri:
        raise Conflict("对象标识冲突，不能上传")
    if guard["state"] != "ready":
        raise Conflict("同名对象正在处理或结果不确定，需人工核查")


def _require_no_foreign_kb(session: Session, uri: str, kb_id: int) -> None:
    # 同 URI 若被其他知识库的活文档引用：fail closed 拒绝，不写屏障、不动对象、
    # 不软删别的库文档（跨库同名同日上传共享 URI 会静默丢失历史数据）。
    foreign = foreign_kb_ids_using_uri(session, uri, kb_id)
    if foreign:
        raise Conflict(
            f"同名对象已被其他知识库 {foreign} 的文档引用："
            "请改用不同文件名，或先删除对应文档"
        )


def retire_replaced_documents(session: Session, uri: str, kb_id: int) -> None:
    """软删除同库旧文档，并为其知识库登记重建任务。"""
    stale_ids = replacement_document_ids(session, uri, kb_id)
    if not stale_ids:
        return
    affected = session.execute(
        update(KbDocument)
        .where(KbDocument.id.in_(stale_ids), KbDocument.deleted_at.is_(None))
        .values(deleted_at=func.now())
        .returning(KbDocument.kb_id)
        .execution_options(synchronize_session=False)
    ).scalars().all()
    for affected_kb_id in sorted(set(affected)):
        bump_data_revision(session, affected_kb_id)
        enqueue_job(session, affected_kb_id, "reindex", {"reason": "object_replaced"})
