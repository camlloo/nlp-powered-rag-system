"""物理清理的前置判定：能否证明一个版本已经可以安全清除。

清理一个对象必须同时证明三件事，任何一项无法证明都要 fail-closed：

1. **无存活引用**：快照（块或 manifest）与未完成任务都不再引用该版本；
2. **对象独占**：没有其他版本（可跨知识库）共享同一个对象 key；
3. **结果确定**：远端 DELETE 已确认完成，且提交结果可确认。

writing 屏障不是租约：远端请求可能仍在运行，超时不能自动释放。
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select, text

from app.core.errors import AppError
from app.db.models import IngestJob, KbChunk, KbDocumentVersion, KbIndex
from app.db.upload_guard import lock_guard, object_uri_hash

SNAPSHOT_RETAINED = "版本仍被保留快照引用，等待旧快照过期"
VERSION_JOBS_PENDING = "版本仍被未完成任务引用"


class CleanupDeferred(AppError):
    """目标状态不确定或暂不可安全清理，不能报告清理成功。"""

    status_code = 503
    code = "cleanup_deferred"
    retryable = True


def require_cleanup_database(session) -> None:
    """清理依赖 PostgreSQL 行锁与 read committed 语义。"""
    # 与上传相同：锁等待后查询必须看到最新已提交的引用。
    if session.get_bind().dialect.name != "postgresql":
        raise CleanupDeferred("清理需要 PostgreSQL 行锁", retryable=False)
    if session.scalar(text("SHOW transaction_isolation")) != "read committed":
        raise CleanupDeferred("清理需要 read committed 事务隔离级别", retryable=False)


def raise_deferred(deferred: list[CleanupDeferred]) -> None:
    """汇总本次清理遇到的全部问题；没有问题则什么都不做。"""
    if not deferred:
        return
    # 多个问题并存时，只要有一个需要人工核查就不能标记为可自动重试。
    problem = next((item for item in deferred if not item.retryable), deferred[0])
    raise CleanupDeferred(f"清理未完成：{problem.message}", retryable=problem.retryable)


# ---------------------------------------------------------------- 引用判定


def has_rows(session, statement) -> bool:
    return session.execute(statement.limit(1)).first() is not None


def has_active_work(session, kb_id: int) -> bool:
    """知识库是否仍有排队 / 运行中的索引任务（cleanup 自身除外）。"""
    return has_rows(
        session,
        select(IngestJob.id).where(
            IngestJob.kb_id == kb_id,
            IngestJob.job_type != "cleanup",
            IngestJob.status.in_(("queued", "running")),
        ),
    )


def pending_version_jobs(session, version_ids: list[int]) -> bool:
    if not version_ids:
        return False
    return has_rows(
        session,
        select(IngestJob.id).where(
            IngestJob.doc_version_id.in_(version_ids),
            IngestJob.status.in_(("queued", "running")),
        ),
    )


def other_versions_share_uri(session, version_id: int, uri: str) -> bool:
    """是否还有其他版本（可跨知识库）引用同一对象 key。"""
    return has_rows(
        session,
        select(KbDocumentVersion.id).where(
            KbDocumentVersion.storage_uri == uri,
            KbDocumentVersion.id != version_id,
        ),
    )


def blocking_reference(session, kb_id: int, version_id: int) -> str | None:
    """快照 / 未完成任务的阻塞原因；None 表示版本已无这些引用。"""
    if _snapshot_references(session, kb_id, version_id):
        return SNAPSHOT_RETAINED
    if pending_version_jobs(session, [version_id]):
        return VERSION_JOBS_PENDING
    return None


def _snapshot_references(session, kb_id: int, version_id: int) -> bool:
    """版本是否仍被快照引用：块级外键或 manifest 中的文件清单。"""
    if has_rows(session, select(KbChunk.id).where(KbChunk.doc_version_id == version_id)):
        return True
    # 零块文件或尚未写块的快照同样可能在 manifest 中保留版本。
    for manifest in session.execute(
        select(KbIndex.manifest_json).where(KbIndex.kb_id == kb_id)
    ).scalars():
        if _manifest_may_reference(manifest, version_id):
            return True
    return False


def _manifest_may_reference(manifest, version_id: int) -> bool:
    """旧格式或损坏的清单不能证明没有引用，同样视为仍被引用。"""
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), list):
        return True
    files = manifest["files"]
    return any(type(item) is not int for item in files) or version_id in files


# ---------------------------------------------------------------- 屏障与资格


def lock_ready_guard(session, uri: str) -> tuple[str, dict | None]:
    """按 uri_hash 获取屏障行锁，返回 (uri_hash, guard 行或 None)。

    None 表示缺行 = 迁移前遗留，调用方必须保守保留、不得删除对象；
    任何情况下都不为历史 URI 凭空补建 ready，以免误判未决写入已结束。
    """
    digest = object_uri_hash(uri)
    guard = lock_guard(session, digest)
    if guard is None:
        return digest, None
    if guard["uri"] != uri:
        raise CleanupDeferred("对象屏障 URI 与版本记录冲突，不能清理", retryable=False)
    if guard["state"] != "ready" or guard["token"] is not None:
        raise CleanupDeferred("同名对象正在写入或屏障结果不确定，等待屏障解除后再试")
    return digest, guard


def require_writing_guard(session, uri_hash: str, uri: str, token: str) -> None:
    """远端 DELETE 后确认屏障仍由本次清理持有。"""
    guard = lock_guard(session, uri_hash)
    if (
        guard is None
        or guard["uri"] != uri
        or guard["state"] != "writing"
        or guard["token"] != token
    ):
        raise CleanupDeferred("清理屏障已改变；保留版本并核查", retryable=False)


def is_eligible(document, kb, cutoff: dt.datetime) -> bool:
    """文档或其知识库已软删除且超过保留期，才进入物理清理。"""
    if kb is None or document is None or document.kb_id != kb.id:
        return False
    return _expired(kb.deleted_at, cutoff) or _expired(document.deleted_at, cutoff)


def _expired(deleted_at, cutoff: dt.datetime) -> bool:
    return deleted_at is not None and deleted_at < cutoff
