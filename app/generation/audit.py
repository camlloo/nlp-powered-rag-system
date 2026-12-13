"""问答审计：把一次问答的请求、结果与引用全量落库。

审计表没有跨表外键：业务数据（文档 / 会话）清理后记录仍保留，
用于回答"当时基于哪个索引、哪几块证据、给出了什么答案"。
"""

from __future__ import annotations

from sqlalchemy import func, update
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.db.models import Conversation, QaCitation, QaRequest
from app.gateways.client import TokenUsage
from app.generation.prompts import SYSTEM_PROMPT_VERSION
from app.generation.run import CitationInfo, QaRun
from app.retrieval.results import RetrievalResult


def write_qa_audit(
    session_factory: sessionmaker,
    run: QaRun,
    result: RetrievalResult,
    settings: Settings,
    *,
    status: str,
    answer: str | None,
    error_code: str | None,
    citations: list[CitationInfo],
    usage: TokenUsage,
) -> None:
    """记录一次问答的完整轨迹：请求、引用与（随后的）反馈。"""
    with session_factory() as session:
        qa_request = QaRequest(
            request_id=run.request_id,
            tenant_id=run.tenant_id,
            user_id=run.user_id,
            kb_id=run.kb_id,
            index_id=result.index_id,
            conversation_id=run.conversation_id,
            question=run.question,
            answer_status=status,
            retrieval_mode=result.mode,
            answer=answer,
            error_code=error_code,
            latency_ms=run.latency_ms(),
            model_config_json={
                "chat_model": settings.chat_model,
                "prompt_version": SYSTEM_PROMPT_VERSION,
                "top_k": run.top_k,
                "evidence_budget": settings.context_evidence_budget_tokens,
            },
            usage_json={
                "prompt_tokens": usage.prompt_tokens,
                "total_tokens": usage.total_tokens,
            },
        )
        session.add(qa_request)
        session.flush()
        for citation in citations:
            session.add(
                QaCitation(
                    qa_request_id=qa_request.id,
                    source_id=citation.source_id,
                    citation_id=citation.citation_id,
                    chunk_id=citation.chunk_id,
                    doc_version_id=citation.doc_version_id,
                    document_title=citation.document_title,
                    locator=citation.locator,
                    quote=citation.quote,
                )
            )
        if run.conversation_id is not None:
            # 会话最近使用时间 = 最后一轮问答（同一事务，任务列表按此排序）
            session.execute(
                update(Conversation)
                .where(Conversation.id == run.conversation_id)
                .values(updated_at=func.now())
            )
        session.commit()
