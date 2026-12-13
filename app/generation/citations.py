"""引用构建：给每个证据槽发一张"身份证"（citation_id），把 [S1] 和原文连起来。

答案里模型只会写 [S1]，但用户点开引用要看到完整的出处，所以每条引用同时存：

- source_id：请求内的短编号（S1），和答案文本一一对应；
- citation_id：服务端随机生成的不透明标识。用户拿它来查引用详情时
  会重新做权限检查——用随机 ID 而不是自增主键，就是防止有人枚举
  ID 翻别人的引用；
- 块坐标 + 文档标题 + 版本号 + 原文摘录，供详情页还原出处。
"""

from __future__ import annotations

import secrets

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db.models import KbDocument, KbDocumentVersion
from app.generation.context import first_sentence
from app.generation.run import CitationInfo


def build_citations(session_factory: sessionmaker, slots) -> list[CitationInfo]:
    """按证据顺序生成引用：查一次库拿标题和版本号，逐条生成随机标识。"""
    if not slots:
        return []
    doc_version_ids = {slot.doc_version_id for slot in slots}
    with session_factory() as session:
        rows = session.execute(
            select(KbDocumentVersion.id, KbDocument.title, KbDocumentVersion.version_no)
            .join(KbDocument, KbDocument.id == KbDocumentVersion.document_id)
            .where(KbDocumentVersion.id.in_(doc_version_ids))
        ).all()
    title_map = {row_id: (title, version_no) for row_id, title, version_no in rows}

    citations: list[CitationInfo] = []
    for slot in slots:
        title, version_no = title_map.get(slot.doc_version_id, ("未知文档", 0))
        citations.append(
            CitationInfo(
                source_id=slot.source_id,
                # 随机标识：不可预测、不可枚举，查详情时重新授权
                citation_id=secrets.token_urlsafe(16),
                chunk_id=slot.chunk_id,
                doc_version_id=slot.doc_version_id,
                document_title=title,
                document_version=version_no,
                locator=slot.locator,
                quote=first_sentence(slot.content),
            )
        )
    return citations
