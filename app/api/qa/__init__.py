"""问答接口：SSE 流式问答与非流式问答。

业务结果以 status 表达（200）；知识库状态变化返回 409。
引用与反馈的子路由见 citations.py 与 feedback.py。
"""

from __future__ import annotations

import json

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.api.conversations import get_own_conversation
from app.api.deps import PrincipalDep, SessionDep, build_qa_service, require_kb_access
from app.api.qa.citations import router as citations_router
from app.api.qa.feedback import router as feedback_router
from app.core.errors import AppError
from app.db.spaces import get_or_create_main_space
from app.schemas.qa import CitationOut, QaRequestModel, QaResponse

router = APIRouter()
router.include_router(citations_router)
router.include_router(feedback_router)


def _sse(event: str, data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False)
    return "event: " + event + "\ndata: " + payload + "\n\n"


def _resolve_target(
    payload: QaRequestModel, session: SessionDep, principal: PrincipalDep
) -> tuple[int, int | None]:
    """解析检索目标与会话归属，均在流开始前以常规 HTTP 报错：

    - 缺省检索主空间（任何登录用户可问，可见性由检索层过滤）；
      显式传 kb_id 时保持 KB 成员校验（内部机制与测试兼容）。
    - 会话非本人 / 不存在 → 404。
    """
    if payload.kb_id is not None:
        require_kb_access(kb_id=payload.kb_id, session=session, principal=principal)
        kb_id = payload.kb_id
    else:
        kb_id = get_or_create_main_space(session).id
    if payload.conversation_id is not None:
        get_own_conversation(session, payload.conversation_id, principal)
    return kb_id, payload.conversation_id


@router.post("/qa/stream")
async def ask_stream(
    payload: QaRequestModel, session: SessionDep, principal: PrincipalDep
) -> StreamingResponse:
    """SSE 流式问答：meta → citations → delta* → done（或 notice / error）。

    检索与修订号复核在流开始前完成，其间的业务错误（404 / 409 等）
    仍以常规 HTTP 状态返回。
    """
    kb_id, conversation_id = _resolve_target(payload, session, principal)
    service = build_qa_service()

    async def gen():
        try:
            async for event in service.stream_ask(
                kb_id=kb_id,
                principal=principal,
                question=payload.question,
                history=[item.model_dump() for item in payload.history],
                top_k=payload.top_k,
                conversation_id=conversation_id,
            ):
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
    kb_id, conversation_id = _resolve_target(payload, session, principal)
    outcome = await build_qa_service().ask(
        kb_id=kb_id,
        principal=principal,
        question=payload.question,
        history=[item.model_dump() for item in payload.history],
        top_k=payload.top_k,
        conversation_id=conversation_id,
    )
    return QaResponse(
        request_id=outcome.request_id,
        status=outcome.status,
        answer=outcome.answer,
        index_id=outcome.index_id,
        retrieval_mode=outcome.retrieval_mode,
        citations=[CitationOut(**c.to_payload()) for c in outcome.citations],
    )
