"""快照校验与发布：发布前核对块与向量，再用短事务切换 active_index_id。

失败快照不替换现有索引，旧索引持续服务；building 状态的快照不参与检索，
只有发布事务把它置为 ready 并指向为 active。
"""

from __future__ import annotations

import logging

from sqlalchemy import func, select, update
from sqlalchemy.orm import sessionmaker

from app.core.errors import AppError
from app.db.locks import lock_kb
from app.db.models import KbChunk, KbEmbedding, KbIndex
from app.gateways.client import TokenUsage
from app.indexing.snapshot_manifest import RevisionChanged, is_stale

logger = logging.getLogger(__name__)


def validate_snapshot(
    session_factory: sessionmaker, index_id: int, expected_chunks: int, embedding_dim: int
) -> None:
    """发布前完整性校验：块、向量数量与维度必须完全一致。"""
    of_index = select(func.count()).select_from(KbEmbedding).join(
        KbChunk, KbChunk.id == KbEmbedding.chunk_id
    )
    with session_factory() as session:
        chunk_count = session.scalar(
            select(func.count()).select_from(KbChunk).where(KbChunk.index_id == index_id)
        )
        embedding_count = session.scalar(of_index.where(KbChunk.index_id == index_id))
        bad_dims = session.scalar(
            of_index.where(
                KbChunk.index_id == index_id,
                func.vector_dims(KbEmbedding.embedding) != embedding_dim,
            )
        )
    if chunk_count != expected_chunks:
        raise AppError(
            f"块数不一致：库内 {chunk_count} != 预期 {expected_chunks}",
            code="snapshot_invalid",
            status_code=500,
        )
    if embedding_count != expected_chunks:
        raise AppError(
            f"向量数不一致：{embedding_count} != 块数 {expected_chunks}",
            code="snapshot_invalid",
            status_code=500,
        )
    if bad_dims:
        raise AppError(
            f"存在 {bad_dims} 条维度不符的向量",
            code="snapshot_invalid",
            status_code=500,
        )
    logger.info("snapshot validated: index=%s chunks=%s", index_id, chunk_count)


def store_manifest(
    session_factory: sessionmaker,
    index_id: int,
    per_file_counts: dict[int, int],
    usage: TokenUsage,
    cache_hits: int,
) -> None:
    """把构建统计写进快照的 manifest。"""
    with session_factory() as session:
        index = session.get(KbIndex, index_id)
        manifest = dict(index.manifest_json)
        manifest["chunk_counts"] = {str(k): v for k, v in per_file_counts.items()}
        manifest["totals"] = {
            "chunks": sum(per_file_counts.values()),
            "embedding_prompt_tokens": usage.prompt_tokens,
            "embedding_total_tokens": usage.total_tokens,
            "vector_cache_hits": cache_hits,
        }
        index.manifest_json = manifest
        session.commit()


def publish_snapshot(
    session_factory: sessionmaker,
    kb_id: int,
    index_id: int,
    source_revision: int,
    source_acl_revision: int,
) -> None:
    """短事务切换 active_index_id：检索侧按修订号感知新快照。"""
    with session_factory() as session:
        kb = lock_kb(session, kb_id)
        if is_stale(kb, source_revision, source_acl_revision):
            _discard_stale(session, kb, kb_id, index_id, source_revision)
        result = session.execute(
            update(KbIndex)
            .where(
                KbIndex.id == index_id,
                KbIndex.kb_id == kb_id,
                KbIndex.source_revision == source_revision,
                KbIndex.status == "building",
            )
            .values(status="ready")
        )
        if result.rowcount != 1:
            raise RevisionChanged(f"kb={kb_id} index={index_id} 已被替代或不再可发布")
        kb.active_index_id = index_id
        session.commit()


def _discard_stale(session, kb, kb_id: int, index_id: int, source_revision: int) -> None:
    """知识库已删除或修订号变化：把这份快照置为 superseded 后放弃发布。"""
    session.execute(
        update(KbIndex)
        .where(
            KbIndex.id == index_id,
            KbIndex.kb_id == kb_id,
            KbIndex.status == "building",
        )
        .values(status="superseded")
    )
    session.commit()
    current = kb.data_revision if kb is not None else None
    raise RevisionChanged(
        f"kb={kb_id} 已删除或修订号变化：{source_revision} -> {current}，快照不可发布"
    )
