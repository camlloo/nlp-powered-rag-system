"""知识库级清理编排：过期快照、过期文档与整库删除（保留策略入口）。

本模块只决定"该清理谁、何时可以报告成功"，各步协议见：

- cleanup_snapshots.py：过期快照清除与整库删除的原子预检；
- cleanup_documents.py：过期文档版本与整库的清除流程；
- purge.py：单个版本对应对象的删除协议（屏障 + 远端 DELETE + 元数据）。

任一目标不确定即抛 CleanupDeferred，绝不报告成功。知识库父行（tombstone）
及其任务记录始终保留为审计锚点，由运维另行处置；因此整库清理后
kb_retained 恒为 1。遗留对象（迁移前缺屏障）只计数不抛错：重试不会改变结论。
"""

from __future__ import annotations

import datetime as dt
import logging

from app.core.config import Settings
from app.db.models import KbCollection
from app.indexing.cleanup_documents import (
    empty_counts,
    purge_expired_documents,
    purge_whole_kb,
)
from app.indexing.purge_checks import require_cleanup_database

logger = logging.getLogger(__name__)


def cleanup_kb_scope(
    session_factory, settings: Settings, *, kb_id: int, now: dt.datetime | None = None
) -> dict:
    """清理单个知识库；不确定或受阻目标抛 CleanupDeferred，返回各项计数。"""
    now = now or dt.datetime.now(dt.UTC)
    cutoff = now - dt.timedelta(hours=settings.cleanup_retention_hours)
    counts = empty_counts()

    with session_factory() as session:
        require_cleanup_database(session)
        kb = session.get(KbCollection, kb_id)
        if kb is None:
            return counts
        expired = kb.deleted_at is not None and kb.deleted_at < cutoff

    if expired:
        purge_whole_kb(session_factory, settings, kb_id, cutoff, counts)
    else:
        purge_expired_documents(session_factory, settings, kb_id, cutoff, counts)

    _log_outcome(kb_id, counts)
    return counts


def _log_outcome(kb_id: int, counts: dict) -> None:
    if any(counts.values()):
        logger.info("cleanup kb=%s: %s", kb_id, counts)
    if counts["versions_retained"]:
        logger.warning(
            "cleanup kb=%s: 保留 %s 个缺少持久屏障的遗留版本（不删除对象）",
            kb_id, counts["versions_retained"],
        )
