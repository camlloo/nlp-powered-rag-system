"""一次问答请求的上下文与结果对象。

这些数据结构不依赖服务实现，审计、引用与接口层可以单独复用：

- ``QaRun``：请求的固定上下文（租户、问题、修订号），避免在方法间搬运参数；
- ``CitationInfo``：答案里的 [Sn] 与原文块、定位、摘录的映射；
- ``QaOutcome``：一次问答的最终结果（状态、答案、引用、用量）。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from app.gateways.client import TokenUsage


@dataclass(frozen=True)
class QaRun:
    request_id: str
    started: float
    kb_id: int
    tenant_id: int
    user_id: int
    question: str
    top_k: int
    expected_state: tuple[int | None, int, int]
    conversation_id: int | None = None

    def latency_ms(self) -> int:
        return int((time.monotonic() - self.started) * 1000)


@dataclass
class CitationInfo:
    """一条可追溯引用：模型答案里的 [S1] 标识 → 具体文档块与原文摘录。"""

    source_id: str
    citation_id: str  # 不透明标识，GET /citations/{id} 重新授权
    chunk_id: int
    doc_version_id: int
    document_title: str
    document_version: int
    locator: dict
    quote: str

    def to_payload(self, *, include_chunk_ids: bool = False) -> dict:
        """SSE / JSON 共用的引用载荷；流式首包额外带块坐标供前端定位。"""
        payload = {
            "source_id": self.source_id,
            "citation_id": self.citation_id,
            "document_title": self.document_title,
            "document_version": self.document_version,
            "locator": self.locator,
            "quote": self.quote,
        }
        if include_chunk_ids:
            payload["chunk_id"] = self.chunk_id
            payload["doc_version_id"] = self.doc_version_id
        return payload


@dataclass
class QaOutcome:
    request_id: str
    # answered | insufficient_evidence | clarification_required | answer_validation_failed
    status: str
    answer: str | None
    index_id: int | None
    retrieval_mode: str | None
    citations: list[CitationInfo] = field(default_factory=list)
    error_code: str | None = None
    usage: TokenUsage = field(default_factory=TokenUsage)
