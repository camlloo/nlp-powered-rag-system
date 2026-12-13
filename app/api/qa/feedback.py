"""问答反馈：记录有帮助 / 无帮助及原因。"""

from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import PrincipalDep, SessionDep
from app.core.errors import NotFound
from app.db.models import QaFeedback, QaRequest
from app.schemas.qa import FeedbackCreated, FeedbackRequest

router = APIRouter()


@router.post("/feedback", status_code=201, response_model=FeedbackCreated)
def submit_feedback(
    payload: FeedbackRequest, session: SessionDep, principal: PrincipalDep
) -> FeedbackCreated:
    qa_request = session.execute(
        select(QaRequest).where(
            QaRequest.request_id == payload.request_id,
            QaRequest.tenant_id == principal.tenant_id,
            QaRequest.user_id == principal.user_id,
        )
    ).scalar_one_or_none()
    if qa_request is None:
        raise NotFound("问答记录不存在")
    feedback = QaFeedback(
        qa_request_id=qa_request.id,
        user_id=principal.user_id,
        rating=payload.rating,
        reason=payload.reason,
    )
    session.add(feedback)
    session.commit()
    return FeedbackCreated(feedback_id=feedback.id)
