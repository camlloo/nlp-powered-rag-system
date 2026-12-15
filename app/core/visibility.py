"""文档的公开与私有设置，以及检索和列表查询共用的可见性规则。"""

from __future__ import annotations

from sqlalchemy import or_

from app.core.auth import Principal
from app.core.errors import ValidationFailed
from app.db.models import KbDocument


def validate_visibility(visibility: str) -> None:
    if visibility not in ("private", "public"):
        raise ValidationFailed("visibility 仅支持 private / public")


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
