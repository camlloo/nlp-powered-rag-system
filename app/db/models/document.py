"""知识库与文档：知识库、成员、文档、文档版本。

跨表关联都带 kb_id（复合外键）；active_index_id 不设外键，它的同知识库归属与
ready 状态在发布事务中校验，避免循环外键依赖。
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import LargeBinary

from app.db.base import Base


class KbCollection(Base):
    __tablename__ = "kb_collection"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    active_index_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    data_revision: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    acl_revision: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    deleted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())

    __table_args__ = (
        Index("idx_kb_tenant", "tenant_id", "id"),
        UniqueConstraint("tenant_id", "name", name="uq_kb_collection_tenant_name"),
    )


class KbMember(Base):
    """预留表：后期启用成员管理，目前只建表不做业务校验。"""

    __tablename__ = "kb_member"

    kb_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("kb_collection.id"), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)

    __table_args__ = (CheckConstraint("role IN ('owner','editor','viewer')", name="role"),)


class KbDocument(Base):
    __tablename__ = "kb_document"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    kb_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("kb_collection.id"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    current_version_no: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    deleted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    # 权限与组织标签：上传时随上传者写入，是检索级过滤的依据
    uploader_user_id: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default="1"
    )
    visibility: Mapped[str] = mapped_column(String(16), nullable=False, server_default="public")
    org_tag_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    __table_args__ = (
        UniqueConstraint("kb_id", "id", name="uq_kb_document_kb_id"),
        CheckConstraint("visibility IN ('private','public')", name="ck_kb_document_visibility"),
    )


class KbDocumentVersion(Base):
    __tablename__ = "kb_document_version"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    kb_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    document_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    file_sha256: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    storage_uri: Mapped[str] = mapped_column(String(1000), nullable=False)
    parse_status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="pending")
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("document_id", "version_no", name="uq_kb_document_version_document_id"),
        UniqueConstraint("kb_id", "document_id", "id", name="uq_kb_document_version_kb_id"),
        ForeignKeyConstraint(
            ["kb_id", "document_id"],
            ["kb_document.kb_id", "kb_document.id"],
            name="fk_kb_document_version_kb_id_kb_document",
        ),
    )
