"""用户管理：条件查询、管理员授予 / 撤销、删除账号与标签集合整体替换。

删除与变更管理员权限共用同一把管理员行锁（_lock_admin_ids），串行复核
"至少保留一名管理员"。
"""

from __future__ import annotations

from fastapi import APIRouter, Query
from sqlalchemy import delete, func, or_, select

from app.api.deps import AdminDep, SessionDep
from app.core.errors import Conflict, NotFound
from app.db.models import AppUser, Conversation, KbMember, OrgTag, UserOrgTag
from app.schemas.admin import (
    AdminUserItem,
    UserAdminPatchRequest,
    UserListResponse,
    UserTagsPutRequest,
)

router = APIRouter()


@router.get("/users", response_model=UserListResponse)
def list_users(
    session: SessionDep,
    _: AdminDep,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    keyword: str = Query(default="", max_length=100),
    is_admin: bool | None = None,
    org_tag_ids: list[int] | None = Query(default=None),
) -> UserListResponse:
    filters = _user_filters(keyword, is_admin, org_tag_ids)
    total = session.scalar(select(func.count()).select_from(AppUser).where(*filters))
    rows = session.scalars(
        select(AppUser).where(*filters).order_by(AppUser.id).offset(offset).limit(limit)
    ).all()
    return UserListResponse(total=total, items=[user_item(session, user) for user in rows])


@router.patch("/users/{user_id}", response_model=AdminUserItem)
def update_user_admin(
    user_id: int, payload: UserAdminPatchRequest, session: SessionDep, _: AdminDep
) -> AdminUserItem:
    admin_ids = _lock_admin_ids(session)
    user = require_user(session, user_id)
    if user.is_admin and not payload.is_admin and len(admin_ids) <= 1:
        raise Conflict("至少保留一名管理员")
    user.is_admin = payload.is_admin
    session.commit()
    session.refresh(user)
    return user_item(session, user)


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: int, session: SessionDep, principal: AdminDep) -> None:
    """删除账号与成员关系；文档与问答审计保留（上传者 ID 成为悬空历史值）。"""
    admin_ids = _lock_admin_ids(session)
    user = require_user(session, user_id)
    if user.is_admin and len(admin_ids) <= 1:
        raise Conflict("至少保留一名管理员")
    if user.id == principal.user_id:
        raise Conflict("不能删除当前登录账号")
    session.execute(delete(UserOrgTag).where(UserOrgTag.user_id == user.id))
    session.execute(delete(KbMember).where(KbMember.user_id == user.id))
    session.execute(delete(Conversation).where(Conversation.user_id == user.id))
    session.delete(user)
    session.commit()


@router.put("/users/{user_id}/org-tags", response_model=AdminUserItem)
def update_user_tags(
    user_id: int, payload: UserTagsPutRequest, session: SessionDep, _: AdminDep
) -> AdminUserItem:
    user = require_user(session, user_id)
    wanted = sorted(set(payload.tag_ids))
    _require_existing_tags(session, wanted)
    current = set(
        session.scalars(
            select(UserOrgTag.org_tag_id).where(UserOrgTag.user_id == user.id)
        ).all()
    )
    for stale_id in current - set(wanted):
        session.delete(session.get(UserOrgTag, (user.id, stale_id)))
    for fresh_id in set(wanted) - current:
        session.add(UserOrgTag(user_id=user.id, org_tag_id=fresh_id))
    session.commit()
    session.refresh(user)
    return user_item(session, user)


# ---------------------------------------------------------------- 辅助


def user_item(session, user: AppUser) -> AdminUserItem:
    tag_rows = session.execute(
        select(UserOrgTag.org_tag_id, OrgTag.name)
        .join(OrgTag, OrgTag.id == UserOrgTag.org_tag_id)
        .where(UserOrgTag.user_id == user.id)
        .order_by(UserOrgTag.org_tag_id)
    ).all()
    return AdminUserItem(
        user_id=user.id,
        username=user.username,
        display_name=user.display_name,
        is_admin=user.is_admin,
        org_tag_ids=[row[0] for row in tag_rows],
        org_tags=[row[1] for row in tag_rows],
        created_at=user.created_at,
    )


def require_user(session, user_id: int) -> AppUser:
    user = session.scalar(select(AppUser).where(AppUser.id == user_id).with_for_update())
    if user is None:
        raise NotFound("用户不存在")
    return user


def _lock_admin_ids(session) -> list[int]:
    """删除与变更管理员权限共用锁序，串行复核最后管理员保护。"""
    return list(
        session.scalars(
            select(AppUser.id).where(AppUser.is_admin.is_(True))
            .order_by(AppUser.id).with_for_update()
        )
    )


def _user_filters(keyword: str, is_admin: bool | None, org_tag_ids: list[int] | None) -> list:
    filters = []
    if keyword := keyword.strip():
        filters.append(or_(
            AppUser.username.icontains(keyword, autoescape=True),
            AppUser.display_name.icontains(keyword, autoescape=True),
        ))
    if is_admin is not None:
        filters.append(AppUser.is_admin == is_admin)
    if org_tag_ids:
        # 子查询避免多标签用户重复出现，IN 表达任意一个标签匹配即可。
        filters.append(AppUser.id.in_(
            select(UserOrgTag.user_id).where(UserOrgTag.org_tag_id.in_(set(org_tag_ids)))
        ))
    return filters


def _require_existing_tags(session, wanted: list[int]) -> None:
    if not wanted:
        return
    found = set(session.scalars(select(OrgTag.id).where(OrgTag.id.in_(wanted))).all())
    missing = [tag_id for tag_id in wanted if tag_id not in found]
    if missing:
        raise NotFound(f"组织标签不存在：{missing[0]}")
