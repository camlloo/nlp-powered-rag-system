"""引用详情：不透明 citation_id，访问时重新授权，文档已删除则 404。"""

from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import PrincipalDep, SessionDep
from app.core.errors import NotFound
from app.core.visibility import can_view_document
from app.db.models import KbCollection, KbDocument, KbDocumentVersion, QaCitation, QaRequest
from app.schemas.qa import CitationDetailResponse

router = APIRouter()


@router.get("/citations/{citation_id}", response_model=CitationDetailResponse)
def get_citation(
    citation_id: str, session: SessionDep, principal: PrincipalDep
) -> CitationDetailResponse:
    citation = session.execute(
        select(QaCitation).where(QaCitation.citation_id == citation_id)
    ).scalar_one_or_none()
    if citation is None:
        raise NotFound("引用不存在")
    qa_request = session.get(QaRequest, citation.qa_request_id)
    if qa_request is None or qa_request.tenant_id != principal.tenant_id:
        raise NotFound("引用不存在")
    # 去知识库化：KB 级成员校验取消，文档级可见性检查（下方）承担授权

    doc_state = session.execute(
        select(KbDocument, KbDocumentVersion.version_no)
        .join(KbDocumentVersion, KbDocumentVersion.document_id == KbDocument.id)
        .join(KbCollection, KbCollection.id == KbDocument.kb_id)
        .where(
            KbDocumentVersion.id == citation.doc_version_id,
            KbCollection.tenant_id == principal.tenant_id,
            KbCollection.deleted_at.is_(None),
        )
    ).first()
    if doc_state is None or doc_state[0].deleted_at is not None:
        raise NotFound("文档已删除")  # 删除后旧引用不再可访问
    document, version_no = doc_state
    if not can_view_document(
        principal,
        uploader_user_id=document.uploader_user_id,
        visibility=document.visibility,
        org_tag_id=document.org_tag_id,
    ):
        raise NotFound("引用不存在")

    return CitationDetailResponse(
        citation_id=citation.citation_id,
        source_id=citation.source_id,
        document_title=citation.document_title,
        document_version=version_no,
        locator=citation.locator,
        quote=citation.quote,
    )
