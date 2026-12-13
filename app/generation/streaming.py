"""流式问答的事件生成：delta 转发、答案校验、写审计、收尾事件。

流式路径的原则和非流式一样，只是"给答案"的方式变成逐片推送：

- 检索和修订号复核发生在流开始前（见 service.stream_ask），
  这里的职责只管生成阶段；
- 生成中途模型挂了：把已推给用户的碎片记进审计，再发一个 error 事件，
  不假装什么都没发生；
- 流式不做静默重生成（用户已经看到了半个答案，重生成等于倒带），
  校验不过就发 notice 说明"以下是可查证的来源"；
- done 事件照常复核修订号并写审计——推完了不等于万事大吉。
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
    """SSE 事件的统一形状：{"event": 事件名, "data": 载荷}。"""
    return {"event": name, "data": data}


def end_without_answer(service, run: QaRun, result: RetrievalResult) -> dict:
    """检索完就定了结局（澄清 / 证据不足）：不调模型，直接发 done 收场。"""
    answer = None if result.status == "clarification_required" else INSUFFICIENT_ANSWER
    service._finish(run, result, status=result.status, answer=answer)
    return event(
        "done",
        {"status": result.status, "answer": answer, "citations": [], "mode": result.mode},
    )


def end_stale(service, run: QaRun, result: RetrievalResult) -> dict:
    """流开始前发现修订号变了：写审计，发 error 事件，不给过期答案。"""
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
    """边生成边转发；生成完校验引用，写审计，发 done。"""
    accumulated: list[str] = []
    try:
        async for piece in service._chat.generate_stream(
            system_prompt=SYSTEM_PROMPT,
            user_payload=context.user_payload,
            budget_scope_id="qa",
        ):
            if piece["delta"]:
                accumulated.append(piece["delta"])  # 记下来，最后要拼成完整答案校验
                yield event("delta", {"text": piece["delta"]})
    except AppError as exc:
        # 模型中途挂了：已推给用户的碎片如实入账，再发 error 收场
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
