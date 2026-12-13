"""行锁辅助：按固定顺序锁定知识库与文档行。

清理与快照发布都先锁知识库行，再按需锁文档、版本行；锁序（屏障 → 知识库 →
文档 → 版本）必须与上传事务一致，避免反向死锁。返回 None 表示行不存在，
由调用方决定如何处理。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import KbCollection, KbDocument


def lock_kb(session: Session, kb_id: int) -> KbCollection | None:
    return session.execute(
        select(KbCollection).where(KbCollection.id == kb_id).with_for_update()
    ).scalar_one_or_none()


def lock_document(session: Session, document_id: int) -> KbDocument | None:
    return session.execute(
        select(KbDocument).where(KbDocument.id == document_id).with_for_update()
    ).scalar_one_or_none()
