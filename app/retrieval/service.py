"""检索编排：预处理 → 双路独立召回 → RRF 融合 → 规则重排 → MMR 证据选择。

检索阶段决定"模型能看到什么"，每次请求依次做：

1. **查询预处理**：改写指代、扩展同义词、抽实体；需要澄清时直接返回，
   不消耗召回与生成预算。
2. **装载快照**：按知识库行读取 active_index_id 与修订号，再由缓存管理器
   装载并复核；装载期间索引 / 授权变化则要求重试（避免读到旧快照）。
3. **可见性裁剪**：自己的 ∨ 公开 ∨ 组织标签匹配；管理员旁路。
4. **双路召回**：BM25 词项召回 + 向量余弦召回各自独立 TopK；
   查询向量不可用时降级 lexical_only，而不是整体失败。
5. **融合与重排**：RRF 只利用排名，避免相加量纲不同的分值；
   规则重排再按标题 / 实体命中微调。
6. **证据门槛**：MMR 选块后判断证据是否足够；不足则拒答，
   由上层直接返回 insufficient_evidence，不调用生成模型。
"""

from __future__ import annotations

import logging

from app.core.config import Settings, get_settings
from app.core.errors import NotFound
from app.core.visibility import can_view_document
from app.db.kb_state import KbState, active_state, is_live_kb
from app.db.models import KbCollection
from app.db.session import SessionLocal
from app.gateways.embedding import EmbeddingGateway
from app.gateways.errors import EmbeddingUnavailable
from app.gateways.mock import MockEmbeddingGateway
from app.indexing.cache import IndexCacheManager, LoadedIndex
from app.retrieval import bm25 as bm25_module
from app.retrieval.evidence import evaluate_gate, keyword_coverage, select_evidence
from app.retrieval.fusion import dense_topk, rrf_merge
from app.retrieval.query import QueryPlan, preprocess
from app.retrieval.rerank import rerank
from app.retrieval.results import ChannelHit, EvidenceBlock, RetrievalResult

logger = logging.getLogger(__name__)

__all__ = [
    "ChannelHit",
    "EvidenceBlock",
    "RetrievalResult",
    "RetrievalService",
    "visible_chunk_ids",
]


def visible_chunk_ids(loaded: LoadedIndex, principal) -> set[int] | None:
    """检索级可见性裁剪：返回允许的块 ID；None 表示不过滤（管理员或内部调用）。

    权限直接读快照里的冗余列（uploader / visibility / org_tag），
    因此过滤发生在打分之前，未授权内容既不参与排序也不进入上下文。
    """
    if principal is None or principal.can_see_all():
        return None
    return {
        chunk_id
        for chunk_id, record in loaded.records.items()
        if can_view_document(
            principal,
            uploader_user_id=record.uploader_user_id,
            visibility=record.visibility,
            org_tag_id=record.org_tag_id,
        )
    }


class RetrievalService:
    def __init__(
        self,
        cache: IndexCacheManager,
        embedding: EmbeddingGateway | MockEmbeddingGateway,
        settings: Settings | None = None,
    ) -> None:
        self._cache = cache
        self._embedding = embedding
        self._settings = settings or get_settings()

    async def retrieve(
        self,
        *,
        session_factory=SessionLocal,
        kb_id: int,
        tenant_id: int,
        question: str,
        history: list[dict] | None = None,
        top_k: int = 6,
        principal=None,
    ) -> RetrievalResult:
        plan = preprocess(question, history)
        result = RetrievalResult(
            status="insufficient_evidence",
            mode="hybrid",
            kb_id=kb_id,
            index_id=None,
            query_original=question,
            query_expanded=plan.normalized,
            terms=plan.terms,
            entities=plan.entities,
        )
        if plan.clarification_required:
            result.status = "clarification_required"
            return result

        expected = self._expected_state(session_factory, kb_id, tenant_id)
        if expected is None:
            return self._insufficient(result)
        loaded = await self._cache.ensure_loaded(
            session_factory=session_factory,
            kb_id=kb_id,
            tenant_id=tenant_id,
            expected_index_id=expected[0],
            expected_data_revision=expected[1],
            expected_acl_revision=expected[2],
        )
        result.index_id = loaded.index_id
        if not loaded.chunk_ids:
            return self._insufficient(result)

        allowed_ids = visible_chunk_ids(loaded, principal)
        if allowed_ids is not None and not allowed_ids:
            return self._insufficient(result)
        return await self._rank_and_select(result, loaded, plan, tenant_id, allowed_ids, top_k)

    # ---------------------------------------------------------------- 快照

    def _expected_state(self, session_factory, kb_id: int, tenant_id: int) -> KbState | None:
        """读取知识库行的索引 / 修订号；无 active 快照时返回 None。"""
        with session_factory() as session:
            kb = session.get(KbCollection, kb_id)
            if not is_live_kb(kb, tenant_id):
                raise NotFound("知识库不存在")
            return active_state(kb)

    # ---------------------------------------------------------------- 召回与选择

    async def _rank_and_select(
        self,
        result: RetrievalResult,
        loaded: LoadedIndex,
        plan: QueryPlan,
        tenant_id: int,
        allowed_ids: set[int] | None,
        top_k: int,
    ) -> RetrievalResult:
        """双路召回 → RRF 融合 → 规则重排 → MMR 选证据 → 证据门槛。"""
        lexical = self._lexical_hits(loaded, plan, allowed_ids)
        vector_hits, mode = await self._vector_hits(
            loaded, plan.normalized, tenant_id, allowed_ids
        )
        fused = rrf_merge([[cid for cid, _ in lexical], [cid for cid, _ in vector_hits]])
        reranked = rerank(
            plan.terms, plan.entities, fused, loaded.records, top_k=self._settings.rerank_top_k
        )
        evidence_ids = select_evidence(
            [(item.chunk_id, item.rerank_score) for item in reranked],
            loaded.matrix,
            loaded.chunk_ids,
            max_blocks=min(max(1, top_k), self._settings.evidence_max_blocks),
            mmr_lambda=self._settings.mmr_lambda,
        )
        gate = self._evidence_gate(plan, evidence_ids, loaded, vector_hits, bool(fused))

        result.status = "ok" if gate.status == "ok" else "insufficient_evidence"
        result.mode = mode
        result.lexical = [ChannelHit(cid, score) for cid, score in lexical]
        result.vector = [ChannelHit(cid, score, cosine=score) for cid, score in vector_hits]
        result.fused = [ChannelHit(cid, score) for cid, score in fused]
        result.reranked = [ChannelHit(item.chunk_id, item.rerank_score) for item in reranked]
        result.evidence = self._evidence_blocks(evidence_ids, loaded, fused, reranked)
        result.gate = gate.metrics
        return result

    def _lexical_hits(
        self, loaded: LoadedIndex, plan: QueryPlan, allowed_ids: set[int] | None
    ) -> list[tuple[int, float]]:
        """BM25 词项召回；倒排结构挂在快照上，随快照换入换出只构建一次。"""
        index_bm25 = loaded.derived.get("bm25")
        if index_bm25 is None:
            index_bm25 = bm25_module.BM25Index.build(
                loaded.chunk_ids,
                [loaded.records[cid].tokens for cid in loaded.chunk_ids],
                k1=self._settings.bm25_k1,
                b=self._settings.bm25_b,
            )
            loaded.derived["bm25"] = index_bm25
        return index_bm25.search(
            plan.terms, self._settings.channel_top_k, allowed_ids=allowed_ids
        )

    async def _vector_hits(
        self,
        loaded: LoadedIndex,
        query: str,
        tenant_id: int,
        allowed_ids: set[int] | None,
    ) -> tuple[list[tuple[int, float]], str]:
        """向量召回；查询向量不可用时降级为 lexical_only。"""
        try:
            query_vector = await self._embedding.embed_query(query, tenant_id=tenant_id)
        except EmbeddingUnavailable:
            logger.warning("kb=%s 查询向量不可用，降级 BM25 词项召回", loaded.kb_id)
            return [], "lexical_only"
        hits = dense_topk(
            loaded.matrix,
            loaded.chunk_ids,
            query_vector,
            self._settings.channel_top_k,
            allowed_ids=allowed_ids,
        )
        return hits, "hybrid"

    # ---------------------------------------------------------------- 证据

    def _insufficient(self, result: RetrievalResult) -> RetrievalResult:
        """无快照 / 无候选 / 无可见内容：统一返回证据不足，交由上层拒答。"""
        gate = self._gate(has_candidates=False, top_cosine=None, keyword_coverage=0.0)
        result.status = "insufficient_evidence"
        result.gate = gate.metrics
        return result

    def _evidence_gate(
        self,
        plan: QueryPlan,
        evidence_ids: list[int],
        loaded: LoadedIndex,
        vector_hits: list[tuple[int, float]],
        has_candidates: bool,
    ):
        """证据门槛：是否允许调用生成模型。"""
        coverage = (
            keyword_coverage(
                plan.terms, [loaded.records[cid].search_text for cid in evidence_ids]
            )
            if evidence_ids
            else 0.0
        )
        return self._gate(
            has_candidates=has_candidates,
            top_cosine=vector_hits[0][1] if vector_hits else None,
            keyword_coverage=coverage,
        )

    def _gate(self, *, has_candidates: bool, top_cosine: float | None, keyword_coverage: float):
        return evaluate_gate(
            has_candidates=has_candidates,
            top_cosine=top_cosine,
            keyword_coverage=keyword_coverage,
            cosine_floor=self._settings.evidence_gate_cosine_floor,
        )

    def _evidence_blocks(
        self,
        evidence_ids: list[int],
        loaded: LoadedIndex,
        fused: list[tuple[int, float]],
        reranked: list,
    ) -> list[EvidenceBlock]:
        rrf_scores = dict(fused)
        rerank_scores = {item.chunk_id: item.rerank_score for item in reranked}
        blocks = []
        for chunk_id in evidence_ids:
            record = loaded.records[chunk_id]
            blocks.append(
                EvidenceBlock(
                    chunk_id=chunk_id,
                    doc_version_id=record.doc_version_id,
                    title_path=record.title_path,
                    content=record.content,
                    source_locator=record.source_locator,
                    rrf_score=rrf_scores.get(chunk_id, 0.0),
                    rerank_score=rerank_scores.get(chunk_id, 0.0),
                )
            )
        return blocks
