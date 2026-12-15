"""流式问答的 SSE 事件格式。生成、校验和审计由 QaService 处理。"""

from app.generation.run import CitationInfo, QaOutcome

VALIDATION_NOTICE = "答案未通过引用校验，以下为可查证的来源。"


def event(name: str, data: dict) -> dict:
    return {"event": name, "data": data}


def citations_event(citations: list[CitationInfo]) -> dict:
    """只有正文前的引用事件需要块坐标，供前端定位。"""
    sources = [c.to_payload(include_chunk_ids=True) for c in citations]
    return event("citations", {"citations": sources})


def done_event(outcome: QaOutcome, *, latency_ms: int | None = None) -> dict:
    """拒答和澄清沿用精简格式，生成过答案时额外附请求编号和耗时。"""
    data = {
        "status": outcome.status,
        "answer": outcome.answer,
        "citations": [c.to_payload() for c in outcome.citations],
        "mode": outcome.retrieval_mode,
    }
    if latency_ms is not None:
        data.update(request_id=outcome.request_id, latency_ms=latency_ms)
    return event("done", data)
