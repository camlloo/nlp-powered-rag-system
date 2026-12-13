"""检索结果的数据结构。"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ChannelHit:
    """一个召回通道里的命中：块 ID 与该通道的分值。"""

    chunk_id: int
    score: float
    cosine: float | None = None  # 仅向量通道填写


@dataclass
class EvidenceBlock:
    """最终送给生成模型的证据块：正文 + 可回链的原文定位。"""

    chunk_id: int
    doc_version_id: int
    title_path: str
    content: str
    source_locator: dict
    rrf_score: float
    rerank_score: float


@dataclass
class RetrievalResult:
    status: str  # ok | insufficient_evidence | clarification_required
    mode: str  # hybrid | lexical_only
    kb_id: int
    index_id: int | None
    query_original: str
    query_expanded: str
    terms: list[str]
    entities: list[tuple[str, str]]
    lexical: list[ChannelHit] = field(default_factory=list)
    vector: list[ChannelHit] = field(default_factory=list)
    fused: list[ChannelHit] = field(default_factory=list)
    reranked: list[ChannelHit] = field(default_factory=list)
    evidence: list[EvidenceBlock] = field(default_factory=list)
    gate: dict = field(default_factory=dict)
