"""问答审计。即使原文档或会话被清理，仍能回查当时的回答和引用。"""

from __future__ import annotations

from sqlalchemy import func, update
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.db.models import Conversation, QaCitation, QaRequest
from app.generation.prompts import SYSTEM_PROMPT_VERSION
from app.generation.run import QaOutcome, QaRun


def write_qa_audit(
    session_factory: sessionmaker, run: QaRun, outcome: QaOutcome, settings: Settings
) -> None:
    """在同一个事务中记录问答结果、引用和会话最近使用时间。"""
    with session_factory() as session:
        qa_request = QaRequest(
            request_id=run.request_id,
            tenant_id=run.tenant_id,
            user_id=run.user_id,
            kb_id=run.kb_id,
            index_id=outcome.index_id,
            conversation_id=run.conversation_id,
            question=run.question,
            answer_status=outcome.status,
            retrieval_mode=outcome.retrieval_mode,
            answer=outcome.answer,
            error_code=outcome.error_code,
            latency_ms=run.latency_ms(),
            model_config_json={
                "chat_model": settings.chat_model,
                "prompt_version": SYSTEM_PROMPT_VERSION,
                "top_k": run.top_k,
                "evidence_budget": settings.context_evidence_budget_tokens,
            },
            usage_json={
                "prompt_tokens": outcome.usage.prompt_tokens,
                "total_tokens": outcome.usage.total_tokens,
            },
        )
        session.add(qa_request)
        session.flush()
        for citation in outcome.citations:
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
            session.execute(
                update(Conversation)
                .where(Conversation.id == run.conversation_id)
                .values(updated_at=func.now())
            )
        session.commit()
