"""文档可见性规则：自己的 ∨ 公开 ∨ 组织标签匹配；管理员旁路。

同一条规则在系统里有三种形态，都从本模块出，避免各处判断走样：

- ``can_view_document``：对一行文档或一个块的冗余权限列做内存判断；
- ``visibility_filters``：清单查询用的 SQL 条件。
"""

from __future__ import annotations

from sqlalchemy import or_

from app.core.auth import Principal
from app.db.models import KbDocument


def can_view_document(
    principal: Principal | None,
    *,
    uploader_user_id: int,
    visibility: str,
    org_tag_id: int | None,
) -> bool:
    """principal 为空表示内部调用，不做限制。"""
    if principal is None or principal.can_see_all():
        return True
    if uploader_user_id == principal.user_id or visibility == "public":
        return True
    return org_tag_id is not None and org_tag_id in principal.org_tag_ids


def visibility_filters(principal: Principal) -> list:
    """KbDocument 查询的可见性条件，供 ``filters.extend(...)``；管理员返回空列表。"""
    if principal.can_see_all():
        return []
    conditions = [
        KbDocument.uploader_user_id == principal.user_id,
        KbDocument.visibility == "public",
    ]
    if own_org_ids := sorted(principal.org_tag_ids):
        conditions.append(KbDocument.org_tag_id.in_(own_org_ids))
    return [or_(*conditions)]
