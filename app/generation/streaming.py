"""流式问答的收尾事件与生成阶段：逐片转发、引用校验、审计与 done 载荷。

流式路径不做静默重生成——校验失败以 notice + status 标注（"重生成一次"
只用于完整校验后返回的非流式 ask）。函数接收 QaService 实例以复用其
审计与修订号复核逻辑。
"""

from __future__ import annotations

import logging

from app.core.errors import AppError
from app.gateways.client import TokenUsage
from app.generation.prompts import SYSTEM_PROMPT
from app.generation.run import CitationInfo, QaRun
from app.generation.status import INSUFFICIENT_ANSWER, STALE_CODE, STALE_MESSAGE
from app.generation.validator import validate_answer
from app.retrieval.results import RetrievalResult

logger = logging.getLogger(__name__)

VALIDATION_NOTICE = "答案未通过引用校验，以下为可查证的来源。"


def event(name: str, data: dict) -> dict:
    return {"event": name, "data": data}


def end_without_answer(service, run: QaRun, result: RetrievalResult) -> dict:
    """需要澄清或证据不足：不调用模型，直接收尾。"""
    answer = None if result.status == "clarification_required" else INSUFFICIENT_ANSWER
    service._finish(run, result, status=result.status, answer=answer)
    return event(
        "done",
        {"status": result.status, "answer": answer, "citations": [], "mode": result.mode},
    )


def end_stale(service, run: QaRun, result: RetrievalResult) -> dict:
    """流开始前发现修订号已变化：记审计并以 error 事件收场。"""
    service._audit(
        run,
        result,
        status="stale_index",
        answer=None,
        error_code=STALE_CODE,
        citations=[],
        usage=TokenUsage(),
    )
    return event("error", {"code": STALE_CODE, "message": STALE_MESSAGE})


async def stream_generation(
    service, run: QaRun, result: RetrievalResult, context, citations: list[CitationInfo]
):
    """逐片转发生成结果；结束时校验引用、复核修订号并写审计。"""
    accumulated: list[str] = []
    try:
        async for piece in service._chat.generate_stream(
            system_prompt=SYSTEM_PROMPT,
            user_payload=context.user_payload,
            budget_scope_id="qa",
        ):
            if piece["delta"]:
                accumulated.append(piece["delta"])
                yield event("delta", {"text": piece["delta"]})
    except AppError as exc:
        service._audit(
            run,
            result,
            status="generation_failed",
            answer="".join(accumulated) or None,
            error_code=exc.code,
            citations=citations,
            usage=TokenUsage(),
        )
        yield event("error", {"code": exc.code, "message": exc.message})
        return

    answer = "".join(accumulated).strip()
    validation = validate_answer(answer, context.valid_source_ids)
    status = "answered" if validation.ok else "answer_validation_failed"
    if not validation.ok:
        logger.warning("qa=%s 流式答案校验未通过（%s）", run.request_id, validation.error_code)
        yield event("notice", {"code": validation.error_code, "message": VALIDATION_NOTICE})
    service._finish(
        run,
        result,
        status=status,
        answer=answer or None,
        error_code=validation.error_code,
        usage=TokenUsage(prompt_tokens=0, total_tokens=len(answer)),
        citations=citations,
    )
    yield event(
        "done",
        service._done_payload(
            run, result, status=status, answer=answer or None, citations=citations
        ),
    )
