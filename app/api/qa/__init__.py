"""普通与流式问答入口。引用和反馈分别由子路由处理。"""

from __future__ import annotations

import json

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.api.conversations import get_own_conversation
from app.api.deps import PrincipalDep, SessionDep, build_qa_service, resolve_search_kb
from app.api.qa.citations import router as citations_router
from app.api.qa.feedback import router as feedback_router
from app.core.errors import AppError
from app.schemas.qa import QaRequestModel, QaResponse

router = APIRouter()
router.include_router(citations_router)
router.include_router(feedback_router)


def _sse(event: str, data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: {event}\ndata: {payload}\n\n"


def _ask_arguments(payload: QaRequestModel, session: SessionDep, principal: PrincipalDep) -> dict:
    """两种问答都在开始前校验检索范围和会话归属。"""
    kb_id = resolve_search_kb(payload.kb_id, session, principal)
    if payload.conversation_id is not None:
        get_own_conversation(session, payload.conversation_id, principal)
    return {
        "kb_id": kb_id,
        "principal": principal,
        "question": payload.question,
        "history": [item.model_dump() for item in payload.history],
        "top_k": payload.top_k,
        "conversation_id": payload.conversation_id,
    }


@router.post("/qa/stream")
async def ask_stream(
    payload: QaRequestModel, session: SessionDep, principal: PrincipalDep
) -> StreamingResponse:
    """流式问答先发送 meta，再检索证据。流开始后的异常通过 error 事件返回。"""
    arguments = _ask_arguments(payload, session, principal)
    service = build_qa_service()

    async def gen():
        try:
            async for event in service.stream_ask(**arguments):
                yield _sse(event["event"], event["data"])
        except AppError as exc:
            yield _sse("error", exc.to_body())
        except Exception as exc:  # noqa: BLE001  流中异常以 error 事件收尾
            yield _sse("error", {"code": "internal_error", "message": exc.__class__.__name__})

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/qa", response_model=QaResponse)
async def ask(
    payload: QaRequestModel, session: SessionDep, principal: PrincipalDep
) -> QaResponse:
    arguments = _ask_arguments(payload, session, principal)
    outcome = await build_qa_service().ask(**arguments)
    return QaResponse.model_validate(outcome, from_attributes=True)
