"""路由共用的数据库会话、认证主体、权限检查和服务工厂。"""

from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import Principal, authenticate, role_at_least
from app.core.config import Settings, get_settings
from app.core.errors import Conflict, Forbidden, NotFound
from app.db.models import KbCollection, KbDocument, KbMember
from app.db.session import get_session
from app.db.spaces import get_or_create_main_space
from app.gateways.factory import get_chat_gateway, get_embedding_gateway
from app.generation.service import QaService
from app.indexing.cache import get_index_cache
from app.retrieval.service import RetrievalService

SessionDep = Annotated[Session, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def _current_principal(request: Request) -> Principal:
    return authenticate(request)


PrincipalDep = Annotated[Principal, Depends(_current_principal)]


def require_admin(principal: PrincipalDep) -> Principal:
    """全局管理员校验点，管理面接口专用。"""
    if not principal.is_admin:
        raise Forbidden("需要管理员权限")
    return principal


AdminDep = Annotated[Principal, Depends(require_admin)]


def require_kb_access(
    kb_id: int, session: SessionDep, principal: PrincipalDep, min_role: str = "viewer"
) -> KbCollection:
    """统一授权校验点（RBAC）：存在性 + 成员资格 + 角色门槛。

    404 按策略隐藏存在性，403 表示是成员但角色不足；管理员旁路。
    """
    kb = session.scalar(
        select(KbCollection).where(
            KbCollection.id == kb_id,
            KbCollection.tenant_id == principal.tenant_id,
            KbCollection.deleted_at.is_(None),
        )
    )
    if kb is None:
        raise NotFound("知识库不存在")
    if principal.can_see_all():
        return kb
    member = session.get(KbMember, (kb_id, principal.user_id))
    if member is None:
        raise Forbidden("你不是该知识库的成员")
    if not role_at_least(member.role, min_role):
        raise Forbidden("当前角色权限不足")
    return kb


def require_document_editor(session: Session, principal: Principal, document_id: int) -> KbDocument:
    """修改和删除都允许管理员、上传者或知识库编辑者操作。先验权限再报已删除。"""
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


def resolve_search_kb(kb_id: int | None, session: Session, principal: Principal) -> int:
    """缺省检索主空间，由检索层过滤文档。显式指定知识库时先校验成员资格。"""
    if kb_id is None:
        return get_or_create_main_space(session).id
    require_kb_access(kb_id=kb_id, session=session, principal=principal)
    return kb_id


def build_retrieval_service() -> RetrievalService:
    """检索服务：进程内单例的索引缓存与向量网关。"""
    return RetrievalService(get_index_cache(), get_embedding_gateway(), get_settings())


def build_qa_service() -> QaService:
    """问答服务：在检索服务之上接入生成模型。"""
    return QaService(retrieval=build_retrieval_service(), chat=get_chat_gateway())
