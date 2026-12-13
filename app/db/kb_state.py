"""知识库状态读取与修订号递增：多处共用的同一条口径。

``active_index_id`` 指向当前对外服务的快照；``data_revision`` 随内容变化
递增，``acl_revision`` 随授权变化递增。任一修订号变化都会让进行中的
装载与构建失效（调用方据此复核），所以读写必须走本模块，避免各处各写一套。
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.db.models import KbCollection

KbState = tuple[int, int, int]


def is_live_kb(kb: KbCollection | None, tenant_id: int) -> bool:
    """知识库存在、未删除且属于该租户。"""
    return kb is not None and kb.deleted_at is None and kb.tenant_id == tenant_id


def snapshot_state(kb: KbCollection | None) -> KbState | None:
    """(active_index_id, data_revision, acl_revision)；调用方前后比对即可判断是否变化。"""
    if kb is None:
        return None
    return kb.active_index_id, kb.data_revision, kb.acl_revision


def active_state(kb: KbCollection) -> KbState | None:
    """有可用快照时返回 snapshot_state；尚无快照返回 None。"""
    if kb.active_index_id is None:
        return None
    return snapshot_state(kb)


def bump_data_revision(session: Session, kb_ids: int | Iterable[int]) -> None:
    """内容变化（上传、替换、删除、解析状态）：旧快照与缓存随之失效。"""
    _bump(session, kb_ids, KbCollection.data_revision)


def bump_acl_revision(session: Session, kb_ids: int | Iterable[int]) -> None:
    """授权变化（可见性、组织标签）：运行时索引缓存随之重载。"""
    _bump(session, kb_ids, KbCollection.acl_revision)


def _bump(session: Session, kb_ids: int | Iterable[int], field: Any) -> None:
    """数据库侧原子自增，避免覆盖并发的修改；空集合不做任何事。

    单个 ID 渲染为 ``=``，列表渲染为 ``IN``——与各调用点的原语句一一对应。
    """
    if isinstance(kb_ids, int):
        scope: Any = KbCollection.id == kb_ids
    else:
        ids = sorted(set(kb_ids))
        if not ids:
            return
        scope = KbCollection.id.in_(ids)
    session.execute(
        update(KbCollection)
        .where(scope)
        .values({field.name: field + 1})
        .execution_options(synchronize_session=False)
    )
