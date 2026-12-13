"""知识库接口：创建 / 清单 / 删除 / 重建，以及库内文档清单与 KB 面上传。

去知识库化后产品主路径是 /documents（主空间），本模块保留 KB 机制供
内部管理与测试使用；DELETE /documents/{id} 的删除协议也在本模块。
"""

from __future__ import annotations

import datetime as dt
from datetime import datetime

from fastapi import APIRouter, File, Form, Header, Query, UploadFile
from sqlalchemy import select, update
from starlette.concurrency import run_in_threadpool

from app.api.deps import PrincipalDep, SessionDep, SettingsDep, require_kb_access
from app.api.document_queries import document_item, document_page
from app.api.upload_input import read_upload
from app.core.errors import AppError, Conflict, NotFound, ValidationFailed
from app.core.visibility import visibility_filters
from app.db.kb_state import bump_data_revision
from app.db.models import KbCollection, KbDocument, KbMember
from app.db.spaces import MAIN_SPACE_NAME
from app.indexing.jobs import enqueue_job
from app.indexing.upload import create_document_record
from app.schemas.api import (
    DocumentDeleted,
    DocumentListResponse,
    DocumentUploaded,
    KbCreated,
    KbCreateRequest,
    KbDeleted,
    KbItem,
    KbListResponse,
    ReindexAccepted,
)

router = APIRouter()


@router.get("/kbs", response_model=KbListResponse)
def list_kbs(session: SessionDep, principal: PrincipalDep) -> KbListResponse:
    """当前租户的知识库清单（供前端侧栏使用）。"""
    query = (
        select(KbCollection)
        .where(
            KbCollection.tenant_id == principal.tenant_id,
            KbCollection.deleted_at.is_(None),
        )
        .order_by(KbCollection.id)
    )
    if not principal.can_see_all():
        query = query.join(KbMember, KbMember.kb_id == KbCollection.id).where(
            KbMember.user_id == principal.user_id
        )
    rows = session.scalars(query).all()
    return KbListResponse(
        items=[
            KbItem(kb_id=kb.id, name=kb.name, has_index=kb.active_index_id is not None)
            for kb in rows
        ]
    )


@router.post("/kbs", status_code=201, response_model=KbCreated)
def create_kb(payload: KbCreateRequest, session: SessionDep, principal: PrincipalDep) -> KbCreated:
    if payload.name.strip() == MAIN_SPACE_NAME:
        raise Conflict("该名称为系统保留")
    kb = KbCollection(tenant_id=principal.tenant_id, name=payload.name)
    session.add(kb)
    session.flush()
    # kb_member 为预留表：写入 owner 关系，后期 RBAC 启用时直接生效
    session.add(KbMember(kb_id=kb.id, user_id=principal.user_id, role="owner"))
    session.commit()
    return KbCreated(kb_id=kb.id, name=kb.name)


@router.post("/kbs/{kb_id}/documents", status_code=202, response_model=DocumentUploaded)
async def upload_document(
    kb_id: int,
    session: SessionDep,
    principal: PrincipalDep,
    settings: SettingsDep,
    file: UploadFile = File(...),
    visibility: str = Form(default="private"),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> object:
    kb = require_kb_access(kb_id=kb_id, session=session, principal=principal, min_role="editor")
    uploaded = await read_upload(file, settings)  # 413 / 422
    if visibility not in ("private", "public"):
        raise ValidationFailed("visibility 仅支持 private / public")
    # 组织标签：随上传者继承（首个组织标签）；检索级过滤依据
    org_tag_id = sorted(principal.org_tag_ids)[0] if principal.org_tag_ids else None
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
        route=f"documents:{kb_id}",
    )


@router.post("/kbs/{kb_id}/reindex", status_code=202, response_model=ReindexAccepted)
def reindex_kb(kb_id: int, session: SessionDep, principal: PrincipalDep) -> ReindexAccepted:
    require_kb_access(kb_id=kb_id, session=session, principal=principal, min_role="editor")
    job = enqueue_job(session, kb_id, "reindex")
    session.commit()
    return ReindexAccepted(job_id=job.id, kb_id=kb_id)


@router.delete("/kbs/{kb_id}", response_model=KbDeleted)
def delete_kb(kb_id: int, session: SessionDep, principal: PrincipalDep) -> KbDeleted:
    """逻辑删除知识库：同事务写 deleted_at 并递增 data_revision，
    已删知识库的全部接口（检索 / 问答 / 文档 / 引用）立即 404；
    物理清理按保留期异步执行。"""
    kb = require_kb_access(kb_id=kb_id, session=session, principal=principal, min_role="owner")
    if kb.name == MAIN_SPACE_NAME:
        raise Conflict("主空间不可删除")
    if kb.deleted_at is not None:
        raise Conflict("知识库已删除")
    deleted_at = datetime.now(dt.UTC)
    result = session.execute(
        update(KbCollection)
        .where(KbCollection.id == kb_id, KbCollection.deleted_at.is_(None))
        .values(deleted_at=deleted_at, data_revision=KbCollection.data_revision + 1)
    )
    if result.rowcount != 1:
        raise Conflict("知识库已删除")
    cleanup_job = enqueue_job(session, kb_id, "cleanup", {"reason": "kb_deleted"})
    session.commit()
    return KbDeleted(kb_id=kb_id, deleted_at=deleted_at, cleanup_job_id=cleanup_job.id)


@router.get("/kbs/{kb_id}/documents", response_model=DocumentListResponse)
def list_documents(
    kb_id: int,
    session: SessionDep,
    principal: PrincipalDep,
    include_deleted: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> DocumentListResponse:
    """文档清单及当前版本的处理状态；按用户可见性过滤。"""
    require_kb_access(kb_id=kb_id, session=session, principal=principal)
    filters = [KbDocument.kb_id == kb_id]
    if not include_deleted:
        filters.append(KbDocument.deleted_at.is_(None))
    filters.extend(visibility_filters(principal))
    total, rows = document_page(session, filters, limit, offset)
    return DocumentListResponse(
        kb_id=kb_id, total=total, items=[document_item(*row) for row in rows]
    )


@router.delete("/documents/{document_id}", response_model=DocumentDeleted)
def delete_document(
    document_id: int, session: SessionDep, principal: PrincipalDep
) -> DocumentDeleted:
    """逻辑删除：同事务写 deleted_at 并递增 data_revision，
    随后登记重建与物理清理任务。权限：管理员 ∨ 上传者本人 ∨ 知识库 editor。"""
    document = _require_deletable_document(session, principal, document_id)
    deleted_at = datetime.now(dt.UTC)
    result = session.execute(
        update(KbDocument)
        .where(KbDocument.id == document_id, KbDocument.deleted_at.is_(None))
        .values(deleted_at=deleted_at)
    )
    if result.rowcount != 1:
        raise Conflict("文档已删除")
    # 与删除同事务使用数据库原子增量，避免覆盖并发的上传或替换修订号。
    bump_data_revision(session, document.kb_id)
    reindex_job = enqueue_job(
        session,
        document.kb_id,
        "reindex",
        {
            "reason": "document_deleted", "document_id": document_id,
            "uploader_user_id": principal.user_id,
        },
    )
    cleanup_job = enqueue_job(
        session,
        document.kb_id,
        "cleanup",
        {"reason": "document_deleted", "uploader_user_id": principal.user_id},
    )
    session.commit()
    return DocumentDeleted(
        document_id=document_id,
        deleted_at=deleted_at,
        reindex_job_id=reindex_job.id,
        cleanup_job_id=cleanup_job.id,
    )


def _require_deletable_document(session, principal, document_id: int) -> KbDocument:
    """删除资格：管理员 ∨ 上传者本人 ∨ 知识库 editor；不存在 404，已删除 409。"""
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


@router.post("/kbs/{kb_id}/members", include_in_schema=True)
def add_member(kb_id: int, session: SessionDep, principal: PrincipalDep) -> None:
    """预留接口：后期以 JWT RBAC 实现。"""
    require_kb_access(kb_id=kb_id, session=session, principal=principal)
    raise AppError(
        "成员管理为预留接口，后期以 JWT RBAC 实现",
        code="not_implemented",
        status_code=501,
    )
