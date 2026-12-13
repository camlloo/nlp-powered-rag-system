"""索引快照：一次构建产生的 kb_index，以及它包含的块与向量。"""

from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import LargeBinary

from app.db.base import Base


class KbIndex(Base):
    """一次完整的索引快照（非单文件）；building 状态不参与检索。"""

    __tablename__ = "kb_index"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    kb_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("kb_collection.id"), nullable=False
    )
    source_revision: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="building")
    embedding_model: Mapped[str] = mapped_column(String(80), nullable=False)
    embedding_dim: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    pipeline_version: Mapped[str] = mapped_column(String(80), nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    manifest_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("kb_id", "id", name="uq_kb_index_kb_id"),
        CheckConstraint("embedding_dim = 1024", name="embedding_dim"),
        Index("idx_index_state", "kb_id", "status", "id"),
    )


class KbChunk(Base):
    __tablename__ = "kb_chunk"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    kb_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    index_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    document_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    doc_version_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    chunk_no: Mapped[int] = mapped_column(Integer, nullable=False)
    title_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    # 三种文本口径：content 用于回答展示；search_text 供 BM25 词项；embedding_input 供向量化
    content: Mapped[str] = mapped_column(Text, nullable=False)
    search_text: Mapped[str] = mapped_column(Text, nullable=False)
    embedding_input: Mapped[str] = mapped_column(Text, nullable=False)
    input_sha256: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    tokens: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    keywords: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    source_locator: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # 冗余权限列：与向量同批写入，检索级过滤无需 JOIN 文档表
    uploader_user_id: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default="1"
    )
    visibility: Mapped[str] = mapped_column(String(16), nullable=False, server_default="public")
    org_tag_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    __table_args__ = (
        UniqueConstraint("index_id", "doc_version_id", "chunk_no", name="uq_kb_chunk_index_id"),
        CheckConstraint("visibility IN ('private','public')", name="ck_kb_chunk_visibility"),
        Index("idx_kb_chunk_visibility", "kb_id", "visibility", "org_tag_id"),
        ForeignKeyConstraint(
            ["kb_id", "index_id"],
            ["kb_index.kb_id", "kb_index.id"],
            name="fk_kb_chunk_kb_id_kb_index",
        ),
        ForeignKeyConstraint(
            ["kb_id", "document_id", "doc_version_id"],
            [
                "kb_document_version.kb_id",
                "kb_document_version.document_id",
                "kb_document_version.id",
            ],
            name="fk_kb_chunk_kb_id_kb_document_version",
        ),
        Index("idx_chunk_scope", "kb_id", "index_id", "id"),
    )


class KbEmbedding(Base):
    __tablename__ = "kb_embedding"

    chunk_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("kb_chunk.id"), primary_key=True
    )
    embedding: Mapped[Any] = mapped_column(Vector(1024), nullable=False)
