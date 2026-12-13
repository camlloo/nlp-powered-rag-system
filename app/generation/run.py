"""一次问答的数据对象：请求上下文、单条引用、最终结果。

这几个结构不依赖具体服务实现，审计、引用和接口层都能单独复用：

- QaRun：这次问答的"身份证"——谁在哪个库问了什么，以及进题时抄下的
  知识库修订号（出答案前再对一遍，变了就说明库被动过）；
- CitationInfo：一条引用的完整信息，能序列化给前端也能写进审计表；
- QaOutcome：一次问答的最终交付：状态、答案、引用、用量。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from app.gateways.client import TokenUsage


@dataclass(frozen=True)
class QaRun:
    """一次问答的固定上下文；expected_state 是进题时的（索引号，修订号）。"""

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
        """这次问答跑了多少毫秒（从对象创建算起）。"""
        return int((time.monotonic() - self.started) * 1000)


@dataclass
class CitationInfo:
    """一条可追溯引用：答案里的 [S1] 对应哪块原文、什么位置、摘了哪句。"""

    source_id: str
    citation_id: str  # 不透明随机标识，GET /citations/{id} 时重新授权
    chunk_id: int
    doc_version_id: int
    document_title: str
    document_version: int
    locator: dict
    quote: str

    def to_payload(self, *, include_chunk_ids: bool = False) -> dict:
        """序列化成接口载荷；流式首包额外带块坐标，前端定位高亮用。"""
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
    """一次问答的最终结果（非流式接口的返回体就由它展开）。"""

    request_id: str
    # answered | insufficient_evidence | clarification_required | answer_validation_failed
    status: str
    answer: str | None
    index_id: int | None
    retrieval_mode: str | None
    citations: list[CitationInfo] = field(default_factory=list)
    error_code: str | None = None
    usage: TokenUsage = field(default_factory=TokenUsage)
