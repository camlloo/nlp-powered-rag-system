"""账号与组织：用户、组织标签、用户与标签的多对多关系。"""

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, ForeignKey, Identity, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AppUser(Base):
    """用户账号及管理员权限，口令使用 scrypt 哈希。"""

    __tablename__ = "app_user"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())

    __table_args__ = (UniqueConstraint("username", name="uq_app_user_username"),)


class OrgTag(Base):
    """组织标签（如部门）：用户打标，文档随上传者继承。"""

    __tablename__ = "org_tag"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())

    __table_args__ = (UniqueConstraint("name", name="uq_org_tag_name"),)


class UserOrgTag(Base):
    __tablename__ = "user_org_tag"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("app_user.id"), primary_key=True
    )
    org_tag_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("org_tag.id"), primary_key=True
    )
