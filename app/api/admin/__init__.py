"""管理面接口：全量重建入口、组织标签管理与用户管理（管理员专用）。

标签删除会改动块级冗余的 ``org_tag_id``，属授权变化：受影响知识库在同一事务中
递增 ``acl_revision``，运行时索引缓存随之在下一次请求自动重载。
子路由见 org_tags.py 与 users.py。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.admin.org_tags import router as org_tags_router
from app.api.admin.users import router as users_router
from app.api.deps import AdminDep, SessionDep
from app.db.models import IngestJob
from app.db.spaces import get_or_create_main_space
from app.schemas.api import ReindexAccepted

router = APIRouter(prefix="/admin")
router.include_router(org_tags_router)
router.include_router(users_router)


@router.post("/reindex", status_code=202, response_model=ReindexAccepted)
def reindex_main_space(session: SessionDep, _: AdminDep) -> ReindexAccepted:
    """全量重建主空间索引（去知识库化后的唯一重建入口，管理员专用）。"""
    kb = get_or_create_main_space(session)
    job = IngestJob(kb_id=kb.id, job_type="reindex", payload_json={})
    session.add(job)
    session.commit()
    return ReindexAccepted(job_id=job.id, kb_id=kb.id)
