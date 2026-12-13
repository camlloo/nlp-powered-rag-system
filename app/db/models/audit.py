"""会话与问答审计：会话分组，以及每次问答的请求、引用和反馈。

qa_* 是审计表，不设跨表外键：业务数据（文档、会话）清理后记录仍然保留。
"""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Conversation(Base):
    """任务 / 会话：多轮问答的分组，供前端任务列表展示与历史还原。"""

    __tablename__ = "conversation"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())

    __table_args__ = (Index("idx_conversation_user_time", "user_id", "updated_at"),)


class QaRequest(Base):
    __tablename__ = "qa_request"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    kb_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    index_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # 会话删除后这里成为悬空的历史值
    conversation_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    answer_status: Mapped[str] = mapped_column(String(32), nullable=False)
    retrieval_mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    model_config_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    usage_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("request_id", name="uq_qa_request_request_id"),
        Index("idx_qa_request_kb_time", "kb_id", "created_at"),
        Index("idx_qa_request_conversation", "conversation_id", "id"),
    )


class QaCitation(Base):
    __tablename__ = "qa_citation"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    qa_request_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("qa_request.id"), nullable=False
    )
    source_id: Mapped[str] = mapped_column(String(8), nullable=False)
    citation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    chunk_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    doc_version_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    document_title: Mapped[str] = mapped_column(String(300), nullable=False)
    locator: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    quote: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (UniqueConstraint("citation_id", name="uq_qa_citation_citation_id"),)


class QaFeedback(Base):
    __tablename__ = "qa_feedback"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    qa_request_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("qa_request.id"), nullable=False
    )
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    rating: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())

    __table_args__ = (CheckConstraint("rating IN ('helpful','unhelpful')", name="rating"),)
