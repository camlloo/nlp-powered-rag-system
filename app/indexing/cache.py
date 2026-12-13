"""运行时索引缓存：把一份快照装进内存，让检索能"全库打分"。

检索要给全库的块打分排序，光查数据库一页页翻是不行的，所以把一份快照
整包装进内存：每块的正文、检索词、向量矩阵、权限列一次到位。要点：

- 每个知识库只留最近一份装载结果，新的换旧的，原子替换；BM25 倒排这类
  派生结构挂在 derived 上，跟着快照一起换，不用每次重算。
- 只装 ready 快照里未删除文档的块；权限列跟块一起装，检索期不再查库。
- 装载完复核知识库的修订号：装载期间有人发了新快照、删了文档或改了
  权限，这次装载直接作废（报 Conflict 让调用方重试），宁可重跑不用旧的。
- 估算出来的内存量超预算就报错，绝不悄悄少装几块。
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.core.errors import Conflict
from app.db.kb_state import KbState, active_state, is_live_kb
from app.db.models import KbChunk, KbCollection, KbDocument, KbEmbedding, KbIndex
from app.db.session import SessionLocal

logger = logging.getLogger(__name__)


@dataclass
class ChunkRecord:
    """内存里的一块：正文、检索词、词项，以及跟着文档冗余下来的权限列。"""

    chunk_id: int
    doc_version_id: int
    title_path: str
    content: str
    search_text: str
    tokens: list[str]
    keywords: list[str]
    source_locator: dict
    uploader_user_id: int = 0
    visibility: str = "public"
    org_tag_id: int | None = None


@dataclass
class LoadedIndex:
    """一份装好的快照：块 ID 列表 + 向量矩阵 + 每块的记录，三者按位置对齐。"""

    kb_id: int
    index_id: int
    tenant_id: int
    data_revision: int
    acl_revision: int
    chunk_ids: list[int] = field(default_factory=list)
    # 与 chunk_ids 按位置一一对应的向量矩阵，第 i 行就是第 i 块的向量
    matrix: np.ndarray = field(default_factory=lambda: np.empty((0, 0), dtype=np.float32))
    records: dict[int, ChunkRecord] = field(default_factory=dict)
    # 派生结构（如 BM25 倒排）按需构建后挂这里，随快照一起换入换出
    derived: dict[str, object] = field(default_factory=dict)

    def matches(
        self,
        *,
        tenant_id: int,
        index_id: int,
        data_revision: int,
        acl_revision: int,
    ) -> bool:
        """缓存里的快照是否就是调用方刚读到的那个状态（索引、修订号全对上）。"""
        return (self.tenant_id, self.index_id, self.data_revision, self.acl_revision) == (
            tenant_id,
            index_id,
            data_revision,
            acl_revision,
        )

    def estimate_bytes(self) -> int:
        """粗估这份快照占多少内存：向量 + 文本 + 每块 200 字节的固定开销。"""
        text_bytes = sum(
            len(r.content) + len(r.search_text) + len(r.title_path) + 32 * len(r.tokens)
            for r in self.records.values()
        )
        return int(self.matrix.nbytes + text_bytes * 2 + 200 * len(self.records))


class IndexCacheManager:
    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._loaded: dict[int, LoadedIndex] = {}

    def get(self, kb_id: int) -> LoadedIndex | None:
        return self._loaded.get(kb_id)

    def swap(self, index: LoadedIndex) -> None:
        self._loaded[index.kb_id] = index

    async def ensure_loaded(
        self,
        *,
        session_factory: sessionmaker = SessionLocal,
        kb_id: int,
        tenant_id: int,
        expected_index_id: int,
        expected_data_revision: int,
        expected_acl_revision: int,
    ) -> LoadedIndex:
        """保证拿到调用方刚读到的那个快照：缓存匹配直接用，否则装一份并复核。"""
        expected = (expected_index_id, expected_data_revision, expected_acl_revision)
        current = self._loaded.get(kb_id)
        if current and current.matches(
            tenant_id=tenant_id,
            index_id=expected_index_id,
            data_revision=expected_data_revision,
            acl_revision=expected_acl_revision,
        ):
            return current
        # 装载可能很慢（几万块 + 向量），丢到线程里干，别卡住事件循环
        index = await asyncio.to_thread(
            self._load, session_factory, kb_id, tenant_id, expected_index_id
        )
        # 装载期间知识库可能变了（发布/删除/撤权），变了就作废这次装载
        self._require_unchanged(session_factory, kb_id, tenant_id, expected)
        self.swap(index)
        logger.info(
            "index cache loaded: kb=%s index=%s chunks=%s est=%.1fMiB",
            kb_id,
            expected_index_id,
            len(index.chunk_ids),
            index.estimate_bytes() / 1048576,
        )
        return index

    def _load(
        self, session_factory: sessionmaker, kb_id: int, tenant_id: int, index_id: int
    ) -> LoadedIndex:
        """从数据库一次取齐：块 + 向量 + 文档权限列。"""
        with session_factory() as session:
            kb = session.get(KbCollection, kb_id)
            if not is_live_kb(kb, tenant_id):
                raise Conflict("知识库不存在或不属于当前租户")
            revisions = (kb.data_revision, kb.acl_revision)
            rows = session.execute(_chunk_rows(kb_id, tenant_id, index_id)).all()
        index = self._build_index(kb_id, tenant_id, index_id, revisions, rows)
        self._check_budget(index.estimate_bytes())
        return index

    def _build_index(
        self,
        kb_id: int,
        tenant_id: int,
        index_id: int,
        revisions: tuple[int, int],
        rows: list,
    ) -> LoadedIndex:
        """把查询行拼成 LoadedIndex；向量逐行堆成矩阵，和块 ID 按位置对齐。"""
        index = LoadedIndex(
            kb_id=kb_id,
            index_id=index_id,
            tenant_id=tenant_id,
            data_revision=revisions[0],
            acl_revision=revisions[1],
        )
        embeddings: list[np.ndarray] = []
        for chunk, embedding, uploader_user_id, visibility, org_tag_id in rows:
            index.chunk_ids.append(chunk.id)
            index.records[chunk.id] = ChunkRecord(
                chunk_id=chunk.id,
                doc_version_id=chunk.doc_version_id,
                title_path=chunk.title_path,
                content=chunk.content,
                search_text=chunk.search_text,
                tokens=list(chunk.tokens),
                keywords=list(chunk.keywords),
                source_locator=dict(chunk.source_locator),
                uploader_user_id=uploader_user_id,
                visibility=visibility,
                org_tag_id=org_tag_id,
            )
            embeddings.append(np.asarray(embedding, dtype=np.float32))
        if embeddings:
            index.matrix = np.stack(embeddings).astype(np.float32)
        else:
            index.matrix = np.empty((0, self._settings.embedding_dim), dtype=np.float32)
        return index

    def _require_unchanged(
        self, session_factory: sessionmaker, kb_id: int, tenant_id: int, expected: KbState
    ) -> None:
        """装载完再读一次知识库行：索引号或修订号变了就放弃这次装载。"""
        with session_factory() as session:
            kb = session.get(KbCollection, kb_id)
            if not is_live_kb(kb, tenant_id) or active_state(kb) != expected:
                raise Conflict("索引装载期间知识库状态发生变化，请重试")

    def _check_budget(self, estimate_bytes: int) -> None:
        budget = self._settings.index_cache_budget_mb * 1048576
        if budget and estimate_bytes > budget:
            raise Conflict(
                f"索引缓存估算 {estimate_bytes} 字节超出预算 {budget} 字节；"
                "不允许静默截断，请缩小知识库或提高预算"
            )


def _chunk_rows(kb_id: int, tenant_id: int, index_id: int):
    """查询：指定快照里未删除文档的全部块，连带向量与文档的权限列。"""
    return (
        select(
            KbChunk, KbEmbedding.embedding, KbDocument.uploader_user_id,
            KbDocument.visibility, KbDocument.org_tag_id,
        )
        .join(KbEmbedding, KbEmbedding.chunk_id == KbChunk.id)
        .join(KbIndex, (KbIndex.id == KbChunk.index_id) & (KbIndex.kb_id == KbChunk.kb_id))
        .join(
            KbDocument,
            (KbDocument.id == KbChunk.document_id) & (KbDocument.kb_id == KbChunk.kb_id),
        )
        .join(KbCollection, KbCollection.id == KbChunk.kb_id)
        .where(
            KbChunk.kb_id == kb_id,
            KbChunk.index_id == index_id,
            KbIndex.status == "ready",  # 只装发布完成的快照
            KbDocument.deleted_at.is_(None),
            KbCollection.tenant_id == tenant_id,
        )
        .order_by(KbChunk.id)
    )


@lru_cache
def get_index_cache() -> IndexCacheManager:
    """进程内单例：所有请求共用一份缓存，命中率才有意义。"""
    return IndexCacheManager()
