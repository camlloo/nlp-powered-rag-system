"""检索调试接口，返回各通道的排名、分数与最终证据。"""

from fastapi import APIRouter

from app.api.deps import PrincipalDep, SessionDep, build_retrieval_service, resolve_search_kb
from app.schemas.retrieval import RetrievalDebugRequest, RetrievalDebugResponse

router = APIRouter()


@router.post("/retrieval/debug", response_model=RetrievalDebugResponse)
async def retrieval_debug(
    payload: RetrievalDebugRequest, session: SessionDep, principal: PrincipalDep
) -> RetrievalDebugResponse:
    kb_id = resolve_search_kb(payload.kb_id, session, principal)
    result = await build_retrieval_service().retrieve(
        kb_id=kb_id,
        tenant_id=principal.tenant_id,
        question=payload.question,
        history=[item.model_dump() for item in payload.history],
        top_k=payload.top_k,
        principal=principal,
    )
    return RetrievalDebugResponse.model_validate(result, from_attributes=True)
