"""块与向量入库：块列与向量同批写入，保证检索过滤与向量一一对应。

每个块同时保存展示正文、检索文本（BM25）、嵌入输入与权限冗余列；
权限列与向量同批落库，检索期无需 JOIN 文档表即可裁剪可见性。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

import numpy as np
from sqlalchemy.orm import sessionmaker

from app.db.models import KbChunk, KbEmbedding, KbIndex
from app.indexing.jobs import LeaseKeeper
from app.schemas.contracts import ChunkDraft

EMBED_BATCH_ROWS = 200  # 每批入库的 chunk 行数


@dataclass
class DraftRow:
    """待入库的块草稿：携带来源文档的权限字段。"""

    doc_version_id: int
    document_id: int
    draft: ChunkDraft
    uploader_user_id: int = 1
    visibility: str = "public"
    org_tag_id: int | None = None


def insert_chunks(
    session_factory: sessionmaker,
    index_id: int,
    rows: list[DraftRow],
    vectors: np.ndarray,
    lease: LeaseKeeper,
) -> None:
    """向新快照分批写入。向量与草稿顺序一致，两者按同一段下标取出。"""
    with session_factory() as session:
        kb_id = session.get(KbIndex, index_id).kb_id
        chunk_nos: dict[int, int] = {}  # 同一文件版本的块号跨批次连续
        for start in range(0, len(rows), EMBED_BATCH_ROWS):
            end = start + EMBED_BATCH_ROWS
            chunks = [_chunk(kb_id, index_id, row, chunk_nos) for row in rows[start:end]]
            session.add_all(chunks)
            session.flush()  # 先取得块 ID，再写对应向量
            for chunk, vector in zip(chunks, vectors[start:end], strict=True):
                session.add(KbEmbedding(chunk_id=chunk.id, embedding=vector))
            session.commit()
            if end < len(rows):
                lease.renew()


def _chunk(kb_id: int, index_id: int, row: DraftRow, chunk_nos: dict[int, int]) -> KbChunk:
    """块号在文件版本内从 0 递增。"""
    # draft.content 用于回答展示；search_text 供 BM25；embedding_input 供向量化
    draft = row.draft
    chunk_no = chunk_nos.get(row.doc_version_id, 0)
    chunk_nos[row.doc_version_id] = chunk_no + 1
    return KbChunk(
        kb_id=kb_id,
        index_id=index_id,
        document_id=row.document_id,
        doc_version_id=row.doc_version_id,
        chunk_no=chunk_no,
        title_path=" > ".join(draft.title_path),
        content=draft.content,
        search_text=draft.search_text,
        embedding_input=draft.embedding_input,
        input_sha256=hashlib.sha256(draft.embedding_input.encode("utf-8")).digest(),
        tokens=list(draft.tokens),
        keywords=list(draft.keywords),
        source_locator=dict(draft.source_locator),
        uploader_user_id=row.uploader_user_id,
        visibility=row.visibility,
        org_tag_id=row.org_tag_id,
    )
