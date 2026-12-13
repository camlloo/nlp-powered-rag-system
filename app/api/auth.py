"""认证接口：注册、登录、当前用户。

POST /auth/register  创建用户，组织成员身份由管理员分配
POST /auth/login     校验口令，签发 JWT
GET  /auth/me        当前用户与组织标签

模块级 ``SessionLocal`` 与 ``get_settings`` 保留在模块命名空间，便于测试替换。
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.auth import authenticate, hash_password, issue_jwt, verify_password
from app.core.config import get_settings
from app.core.errors import Conflict, Forbidden, NotFound, Unauthorized
from app.db.models import AppUser, OrgTag, UserOrgTag
from app.db.session import SessionLocal
from app.schemas.auth import AuthResponse, LoginRequest, MeResponse, RegisterRequest

router = APIRouter()


def _auth_response(token: str, user: MeResponse) -> AuthResponse:
    return AuthResponse(access_token=token, user=user)


def _own_tags(session, user_id: int) -> list[str]:
    """登录与“当前用户”共用的组织标签清单（按标签 ID 序）。"""
    return list(
        session.execute(
            select(OrgTag.name)
            .join(UserOrgTag, UserOrgTag.org_tag_id == OrgTag.id)
            .where(UserOrgTag.user_id == user_id)
        ).scalars().all()
    )


@router.post("/auth/register", status_code=201, response_model=AuthResponse)
def register(payload: RegisterRequest) -> AuthResponse:
    if payload.org_tags:
        raise Forbidden("组织成员身份须由管理员在用户管理中分配")
    settings = get_settings()
    with SessionLocal() as session:
        if session.scalar(select(AppUser).where(AppUser.username == payload.username)):
            raise Conflict("用户名已被注册")
        user = AppUser(
            username=payload.username,
            password_hash=hash_password(payload.password),
            display_name=payload.display_name or payload.username,
        )
        session.add(user)
        try:
            session.flush()
        except IntegrityError as exc:
            # 并发注册同名：唯一约束冲突同样按 409 处理
            if exc.orig.diag.constraint_name == "uq_app_user_username":
                raise Conflict("用户名已被注册") from exc
            raise
        token = issue_jwt(user.id, user.username, settings)
        session.commit()
        return _auth_response(token, MeResponse(
            user_id=user.id,
            username=user.username,
            display_name=user.display_name,
            is_admin=user.is_admin,
            org_tags=payload.org_tags,
        ))


@router.post("/auth/login", response_model=AuthResponse)
def login(payload: LoginRequest) -> AuthResponse:
    settings = get_settings()
    with SessionLocal() as session:
        user = session.scalar(select(AppUser).where(AppUser.username == payload.username))
        if user is None or not verify_password(payload.password, user.password_hash):
            raise Unauthorized("用户名或密码错误")
        return _auth_response(
            issue_jwt(user.id, user.username, settings),
            MeResponse(
                user_id=user.id,
                username=user.username,
                display_name=user.display_name,
                is_admin=user.is_admin,
                org_tags=_own_tags(session, user.id),
            ),
        )


@router.get("/auth/me", response_model=MeResponse)
def me(request: Request) -> MeResponse:
    principal = authenticate(request)
    with SessionLocal() as session:
        user = session.get(AppUser, principal.user_id)
        if user is None:
            raise NotFound("用户不存在")
        return MeResponse(
            user_id=user.id,
            username=user.username,
            display_name=user.display_name,
            is_admin=user.is_admin,
            org_tags=principal.org_tag_names,
        )
