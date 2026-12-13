"""检索编排：一次提问从进来到选出证据的完整流程。

    预处理 -> 装载快照 -> 可见性裁剪 -> 双路召回 -> 合并重排 -> 选证据定去留

一步步说：

1. 预处理：收拾查询词、抽实体、处理指代；需要用户澄清就直接返回，
   不浪费后面的召回和生成（见 query.py）。
2. 装载快照：先读知识库行拿到当前索引号和修订号，缓存匹配就直接用，
   不匹配就重新装载；装载完再复核一遍修订号，变了就报 Conflict 让
   调用方重试——绝不用旧快照回答问题（见 cache.py）。
3. 可见性裁剪：先按"自己的 / 公开的 / 同组织的"筛出允许参与打分的块，
   没权限的内容不进排序，更不会进答案（见 visibility 判断）。
4. 双路召回：BM25 靠关键词对上（bm25.py），向量靠语义像（fusion.py），
   各自独立取前 50；向量服务挂了就只用 BM25，标注 lexical_only。
5. 合并重排：RRF 把两份排名合成一份（fusion.py），规则重排再按标题和
   实体命中微调（rerank.py）。
6. 选证据定去留：MMR 选块兼顾相关和不重复（evidence.py），选出来够格
   就 ok，不够格就 insufficient_evidence——上层直接拒答，不浪费生成。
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
    """算出当前用户能看哪些块；None 表示不用过滤（管理员或内部调用）。

    权限信息在建索引时就写进了每块的冗余列，所以这里纯内存判断，
    不用回数据库；过滤发生在打分之前，没权限的块根本不参与排序。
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
        """检索主流程：从一句原话到最终证据，任何一步走不通都会明确标出来。"""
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
            return self._insufficient(result)  # 库里还没有任何建好的索引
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
            return self._insufficient(result)  # 索引里一个块都没有

        allowed_ids = visible_chunk_ids(loaded, principal)
        if allowed_ids is not None and not allowed_ids:
            return self._insufficient(result)  # 一个可见的块都没有
        return await self._rank_and_select(result, loaded, plan, tenant_id, allowed_ids, top_k)

    # ---------------------------------------------------------------- 快照

    def _expected_state(self, session_factory, kb_id: int, tenant_id: int) -> KbState | None:
        """读知识库行：当前索引号和修订号；库不存在或不属于本租户报 404。"""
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
        """召回、合并、重排、选证据，一路算完把结果填进 result。"""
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
        """BM25 词项召回。倒排索引第一次用时才建，建好挂在快照上随快照走。"""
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
        """向量召回；查询向量服务不可用就降级只用 BM25，不让整个检索挂掉。"""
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
        """无索引 / 无块 / 无可见内容：统一按证据不足处理，交上层拒答。"""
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
        """证据门：决定要不要让大模型开口。指标一并返回，方便调试观察。"""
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
        """把选中的块 ID 还原成带正文和定位的证据块，给生成模型用。"""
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
