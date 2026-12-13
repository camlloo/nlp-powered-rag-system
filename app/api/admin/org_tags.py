"""组织标签管理：清单（含使用计数）、创建、重命名与删除。

删除前先摸清引用面（文档与块的 org_tag_id、受影响知识库），同一事务里剥离
引用并递增 acl_revision，使运行时索引缓存重载。
"""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from app.api.deps import AdminDep, SessionDep
from app.core.errors import Conflict, NotFound
from app.db.kb_state import bump_acl_revision
from app.db.models import KbChunk, KbDocument, OrgTag, UserOrgTag
from app.schemas.admin import (
    OrgTagCreateRequest,
    OrgTagDeleted,
    OrgTagItem,
    OrgTagListResponse,
    OrgTagRenameRequest,
)

router = APIRouter()


def load_tag_counts(session) -> tuple[dict[int, int], dict[int, int]]:
    """一次性取标签的用户数与活跃文档数，避免清单页 N+1。"""
    user_counts: dict[int, int] = dict(
        session.execute(
            select(UserOrgTag.org_tag_id, func.count()).group_by(UserOrgTag.org_tag_id)
        ).all()
    )
    doc_counts: dict[int, int] = dict(
        session.execute(
            select(KbDocument.org_tag_id, func.count())
            .where(
                KbDocument.org_tag_id.isnot(None),
                KbDocument.deleted_at.is_(None),
            )
            .group_by(KbDocument.org_tag_id)
        ).all()
    )
    return user_counts, doc_counts


def tag_item(tag: OrgTag, user_counts: dict[int, int], doc_counts: dict[int, int]) -> OrgTagItem:
    return OrgTagItem(
        tag_id=tag.id,
        name=tag.name,
        user_count=user_counts.get(tag.id, 0),
        document_count=doc_counts.get(tag.id, 0),
        created_at=tag.created_at,
    )


def commit_org_tag(session) -> None:
    """提交标签写入；并发同名冲突（唯一约束）统一映射为 409。"""
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if exc.orig.diag.constraint_name == "uq_org_tag_name":
            raise Conflict("同名组织标签已存在") from exc
        raise


@router.get("/org-tags", response_model=OrgTagListResponse)
def list_org_tags(session: SessionDep, _: AdminDep) -> OrgTagListResponse:
    tags = session.scalars(select(OrgTag).order_by(OrgTag.id)).all()
    user_counts, doc_counts = load_tag_counts(session)
    return OrgTagListResponse(
        total=len(tags),
        items=[tag_item(tag, user_counts, doc_counts) for tag in tags],
    )


@router.post("/org-tags", status_code=201, response_model=OrgTagItem)
def create_org_tag(payload: OrgTagCreateRequest, session: SessionDep, _: AdminDep) -> OrgTagItem:
    if session.scalar(select(OrgTag).where(OrgTag.name == payload.name)) is not None:
        raise Conflict("同名组织标签已存在")
    tag = OrgTag(name=payload.name)
    session.add(tag)
    commit_org_tag(session)
    session.refresh(tag)
    return tag_item(tag, {}, {})


@router.patch("/org-tags/{tag_id}", response_model=OrgTagItem)
def rename_org_tag(
    tag_id: int, payload: OrgTagRenameRequest, session: SessionDep, _: AdminDep
) -> OrgTagItem:
    tag = session.get(OrgTag, tag_id)
    if tag is None:
        raise NotFound("组织标签不存在")
    if payload.name != tag.name:
        if session.scalar(select(OrgTag).where(OrgTag.name == payload.name)) is not None:
            raise Conflict("同名组织标签已存在")
        tag.name = payload.name
        commit_org_tag(session)
        session.refresh(tag)
    user_counts, doc_counts = load_tag_counts(session)
    return tag_item(tag, user_counts, doc_counts)


@router.delete("/org-tags/{tag_id}", response_model=OrgTagDeleted)
def delete_org_tag(tag_id: int, session: SessionDep, _: AdminDep) -> OrgTagDeleted:
    tag = session.get(OrgTag, tag_id)
    if tag is None:
        raise NotFound("组织标签不存在")
    tag_pk = tag.id
    detached, kbs_touched = _detach_tag(session, tag)
    if kbs_touched:
        # 授权变化：递增 acl_revision 使运行时索引缓存失效重载
        bump_acl_revision(session, kbs_touched)
    session.commit()
    return OrgTagDeleted(
        tag_id=tag_pk,
        detached_documents=detached,
        kbs_touched=kbs_touched,
    )


def _detach_tag(session, tag: OrgTag) -> tuple[int, list[int]]:
    """剥离文档与块的标签引用、删除用户关系与标签行，返回 (剥离文档数, 受影响知识库)。"""
    # 先摸清引用面：文档（含软删）与块的去授权化范围、需要失效缓存的 KB
    doc_rows = session.execute(
        select(KbDocument.id, KbDocument.kb_id).where(KbDocument.org_tag_id == tag.id)
    ).all()
    chunk_kb_ids = set(
        session.scalars(
            select(KbChunk.kb_id).where(KbChunk.org_tag_id == tag.id).distinct()
        ).all()
    )
    doc_kb_ids = {kb_id for _, kb_id in doc_rows}
    kbs_touched = sorted(doc_kb_ids | chunk_kb_ids)

    session.execute(
        update(KbDocument).where(KbDocument.org_tag_id == tag.id).values(org_tag_id=None)
    )
    session.execute(update(KbChunk).where(KbChunk.org_tag_id == tag.id).values(org_tag_id=None))
    session.execute(delete(UserOrgTag).where(UserOrgTag.org_tag_id == tag.id))
    session.delete(tag)
    return len(doc_rows), kbs_touched
