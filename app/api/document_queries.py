"""文档清单查询：列表分页、单条取回，以及 API 条目的组装。

文档总是与其当前版本（version_no == current_version_no）一起取出；归属组织名
随行附带，上传者用户名按需附带。过滤条件由调用方通过 filters 传入。
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import AppUser, KbDocument, KbDocumentVersion, OrgTag
from app.schemas.api import DocumentItem

# 文档与其当前版本的连接条件
_CURRENT_VERSION = (KbDocumentVersion.document_id == KbDocument.id) & (
    KbDocumentVersion.version_no == KbDocument.current_version_no
)


def document_item(
    document: KbDocument,
    version: KbDocumentVersion,
    org_name: str | None,
    uploader_username: str | None = None,
) -> DocumentItem:
    """文档行 + 当前版本 → API 条目（清单与单条接口共用）。"""
    return DocumentItem(
        document_id=document.id,
        title=document.title,
        version_no=version.version_no,
        parse_status=version.parse_status,
        visibility=document.visibility,
        org_tag_id=document.org_tag_id,
        org_tag_name=org_name,
        uploader_user_id=document.uploader_user_id,
        uploader_username=uploader_username,
        deleted_at=document.deleted_at,
        created_at=version.created_at,
    )


def document_page(
    session: Session, filters: list, limit: int, offset: int, *, with_uploader: bool = False
) -> tuple[int, list]:
    """按条件取一页文档，返回 (总数, 行)；每行为 (文档, 当前版本, 组织名[, 上传者名])。"""
    total = session.execute(
        select(func.count()).select_from(KbDocument).where(*filters)
    ).scalar_one()
    query = (
        select(KbDocument, KbDocumentVersion, OrgTag.name)
        .join(KbDocumentVersion, _CURRENT_VERSION)
        .outerjoin(OrgTag, OrgTag.id == KbDocument.org_tag_id)
    )
    if with_uploader:
        query = query.outerjoin(
            AppUser, AppUser.id == KbDocument.uploader_user_id
        ).add_columns(AppUser.username)
    rows = session.execute(
        query.where(*filters).order_by(KbDocument.id).offset(offset).limit(limit)
    ).all()
    return total, rows


def current_document_row(session: Session, document_id: int):
    """单个文档及其当前版本、归属组织名。"""
    return session.execute(
        select(KbDocument, KbDocumentVersion, OrgTag.name)
        .join(KbDocumentVersion, _CURRENT_VERSION)
        .outerjoin(OrgTag, OrgTag.id == KbDocument.org_tag_id)
        .where(KbDocument.id == document_id)
    ).one()
