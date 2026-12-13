"""文档接口（去知识库化产品面）：上传归属「个人 / 某组织」+ 公开 / 私有。

- POST   /documents：multipart 上传，scope=personal 或组织名，visibility=public/private；
- GET    /documents：全局文档清单（按用户可见性过滤，附归属组织名）；
- PATCH  /documents/{id}：修改归属与可见性（块级冗余列同步，acl_revision 递增）。

内部落到单一「主空间」（app/db/spaces.py）——快照索引与任务机器以 kb_id 为键，
组织 / 个人与公开 / 私有的检索语义完全由文档级字段承载：
public → 所有人；private+org_tag → 上传者与组织成员；private 无标签 → 仅上传者。

上传的持久化协议（幂等键、对象写入屏障、修订号）在 app/indexing/upload.py；
清单查询的公共部分在 app/api/document_queries.py。
"""

from __future__ import annotations

from fastapi import APIRouter, File, Form, Header, Query, UploadFile
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.deps import PrincipalDep, SessionDep, SettingsDep, require_kb_access
from app.api.document_queries import current_document_row, document_item, document_page
from app.api.upload_input import read_upload
from app.core.auth import Principal
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from app.core.visibility import visibility_filters
from app.db.kb_state import bump_acl_revision
from app.db.models import AppUser, KbChunk, KbCollection, KbDocument, OrgTag
from app.db.spaces import get_or_create_main_space
from app.indexing.upload import create_document_record
from app.schemas.api import (
    DocumentItem,
    DocumentPatchRequest,
    DocumentUploaded,
    GlobalDocumentListResponse,
)

router = APIRouter()


def resolve_org_scope(session: Session, principal: Principal, scope: str) -> int | None:
    """scope → org_tag_id：personal 归个人（无标签），组织名需成员或管理员。"""
    if scope == "personal":
        return None
    name = scope.strip()
    if not name:
        raise ValidationFailed("scope 仅支持 personal 或组织名称")
    tag = session.scalar(select(OrgTag).where(OrgTag.name == name))
    if tag is None:
        raise NotFound(f"组织标签不存在：{name}")
    if not principal.can_see_all() and tag.id not in principal.org_tag_ids:
        raise Forbidden("只能向自己所在的组织添加文档")
    return tag.id


@router.post("/documents", status_code=202, response_model=DocumentUploaded)
async def upload_document(
    session: SessionDep,
    principal: PrincipalDep,
    settings: SettingsDep,
    file: UploadFile = File(...),
    scope: str = Form(default="personal"),
    visibility: str = Form(default="private"),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> object:
    """上传文档：归属个人或组织，公开 / 私有决定检索可见范围。"""
    if visibility not in ("private", "public"):
        raise ValidationFailed("visibility 仅支持 private / public")
    uploaded = await read_upload(file, settings)  # 413 / 422
    org_tag_id = resolve_org_scope(session, principal, scope)
    kb = get_or_create_main_space(session)
    return await run_in_threadpool(
        create_document_record,
        session=session,
        principal=principal,
        settings=settings,
        kb=kb,
        org_tag_id=org_tag_id,
        filename=uploaded.filename,
        content_type=uploaded.content_type,
        payload=uploaded.payload,
        fmt=uploaded.fmt,
        visibility=visibility,
        idempotency_key=idempotency_key,
        route="documents:main",
    )


@router.get("/documents", response_model=GlobalDocumentListResponse)
def list_documents(
    session: SessionDep,
    principal: PrincipalDep,
    include_deleted: bool = False,
    scope: str = Query(default="all", description="all | personal | 组织名称"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> GlobalDocumentListResponse:
    """全局文档清单：仅返回当前用户可见的文档（归属 / 可见性随行返回）。"""
    filters = [
        KbDocument.kb_id.in_(
            select(KbCollection.id).where(
                KbCollection.tenant_id == principal.tenant_id,
                KbCollection.deleted_at.is_(None),
            )
        )
    ]
    if not include_deleted:
        filters.append(KbDocument.deleted_at.is_(None))
    filters.extend(visibility_filters(principal))
    if scope == "personal":
        filters.append(KbDocument.org_tag_id.is_(None))
    elif scope != "all":
        tag = session.scalar(select(OrgTag).where(OrgTag.name == scope.strip()))
        if tag is None:
            raise NotFound(f"组织标签不存在：{scope}")
        filters.append(KbDocument.org_tag_id == tag.id)

    total, rows = document_page(session, filters, limit, offset, with_uploader=True)
    return GlobalDocumentListResponse(total=total, items=[document_item(*row) for row in rows])


@router.patch("/documents/{document_id}", response_model=DocumentItem)
def update_document(
    document_id: int,
    payload: DocumentPatchRequest,
    session: SessionDep,
    principal: PrincipalDep,
) -> DocumentItem:
    """修改归属与可见性（上传者本人 ∨ 管理员 ∨ 原知识库 editor）。

    改动会同步块级冗余列（org_tag_id / visibility），并递增 kb.acl_revision
    ——授权变化使运行时索引缓存重载，检索可见范围即时生效。
    """
    if payload.scope is None and payload.visibility is None:
        raise ValidationFailed("至少提供 scope 或 visibility 之一")
    document = _require_document_editor(session, principal, document_id)

    if payload.scope is not None:
        document.org_tag_id = resolve_org_scope(session, principal, payload.scope)
    if payload.visibility is not None:
        if payload.visibility not in ("private", "public"):
            raise ValidationFailed("visibility 仅支持 private / public")
        document.visibility = payload.visibility

    _sync_chunk_acl(session, document)
    bump_acl_revision(session, document.kb_id)  # 原子递增，避免丢失并发授权变更
    session.commit()

    row = current_document_row(session, document_id)
    uploader_username = session.scalar(
        select(AppUser.username).where(AppUser.id == document.uploader_user_id)
    )
    return document_item(*row, uploader_username)


def _require_document_editor(
    session: Session, principal: Principal, document_id: int
) -> KbDocument:
    """取文档并校验编辑权限：管理员 ∨ 上传者本人 ∨ 原知识库 editor；已删除报 409。"""
    document = session.get(KbDocument, document_id)
    if document is None:
        raise NotFound("文档不存在")
    if not principal.can_see_all() and document.uploader_user_id != principal.user_id:
        require_kb_access(
            kb_id=document.kb_id, session=session, principal=principal, min_role="editor"
        )
    if document.deleted_at is not None:
        raise Conflict("文档已删除")
    return document


def _sync_chunk_acl(session: Session, document: KbDocument) -> None:
    """块级冗余列随文档同步（写入与向量同批的检索级过滤依据）。"""
    session.execute(
        update(KbChunk)
        .where(KbChunk.document_id == document.id, KbChunk.kb_id == document.kb_id)
        .values(org_tag_id=document.org_tag_id, visibility=document.visibility)
    )
