"""引用构建：把证据槽位映射为可追溯的 S1..Sn 引用。

引用是 RAG 可核验性的核心：每条引用同时保存

- 请求内短编号（source_id，如 S1），供答案文本与前端高亮对应；
- 服务端生成的不透明 citation_id（§9.3），访问详情时重新授权，
  避免通过可枚举 ID 读取他人引用；
- 块坐标与原文定位，供 GET /citations/{id} 还原出处。
"""

from __future__ import annotations

import secrets

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db.models import KbDocument, KbDocumentVersion
from app.generation.context import first_sentence
from app.generation.run import CitationInfo


def build_citations(session_factory: sessionmaker, slots) -> list[CitationInfo]:
    """按证据顺序补齐文档标题/版本号，并生成引用标识。"""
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
                # 服务端生成的不可预测标识（§9.3）：避免枚举他人引用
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
