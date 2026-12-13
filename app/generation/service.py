"""问答编排：检索 → 证据门槛 → 上下文 → 生成 → 校验（重生成一次）→ 修订号复核 → 审计。

RAG 链路的关键约束：

- **证据先行**：无合格证据直接 ``insufficient_evidence``，不调用生成模型，
  把"资料不足"与"模型出错"严格区分；
- **受控生成**：答案必须引用上下文里的 [S1]/[S2] 证据，校验失败最多重生成
  一次；仍失败则只展示来源，不输出未校验答案；
- **快照一致**：输出前复核知识库修订号（active_index_id / data_revision /
  acl_revision）；变化说明索引或授权已被替换，返回 409 而不是给出过期答案；
- **全量审计**：qa_request / qa_citation / qa_feedback 三表记录完整轨迹
  （写库细节见 app/generation/audit.py）。

流式路径的事件序列见 app/generation/streaming.py。
"""

from __future__ import annotations

import logging
import time
import uuid

from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.core.errors import Conflict, NotFound
from app.db.kb_state import is_live_kb, snapshot_state
from app.db.models import KbCollection
from app.db.session import SessionLocal
from app.gateways.chat import ChatGateway
from app.gateways.client import TokenUsage
from app.gateways.mock import MockChatGateway
from app.generation.audit import write_qa_audit
from app.generation.citations import build_citations
from app.generation.context import build_context, build_slots
from app.generation.prompts import SYSTEM_PROMPT
from app.generation.run import CitationInfo, QaOutcome, QaRun
from app.generation.status import INSUFFICIENT_ANSWER, STALE_CODE, STALE_MESSAGE
from app.generation.streaming import end_stale, end_without_answer, event, stream_generation
from app.generation.validator import validate_answer
from app.retrieval.service import RetrievalResult, RetrievalService

logger = logging.getLogger(__name__)

# 一次问答允许的最大生成次数：首次 + 校验失败后重生成一次
MAX_GENERATION_ATTEMPTS = 2

__all__ = ["INSUFFICIENT_ANSWER", "CitationInfo", "QaOutcome", "QaRun", "QaService"]


class QaService:
    def __init__(
        self,
        retrieval: RetrievalService,
        chat: ChatGateway | MockChatGateway,
        settings: Settings | None = None,
        session_factory: sessionmaker = SessionLocal,
    ) -> None:
        self._retrieval = retrieval
        self._chat = chat
        self._settings = settings or get_settings()
        self._sessions = session_factory

    async def ask(
        self,
        *,
        kb_id: int,
        principal,
        question: str,
        history: list[dict] | None = None,
        top_k: int = 6,
        conversation_id: int | None = None,
    ) -> QaOutcome:
        """非流式问答：完整校验后一次返回；证据不足时不调用模型。"""
        run = self._open_run(
            kb_id=kb_id,
            principal=principal,
            question=question,
            top_k=top_k,
            conversation_id=conversation_id,
        )
        result = await self._retrieve(run, principal, history)
        if result.status in ("clarification_required", "insufficient_evidence"):
            answer = None if result.status == "clarification_required" else INSUFFICIENT_ANSWER
            return self._finish(run, result, status=result.status, answer=answer)

        context = build_context(build_slots(result.evidence), question, history, self._settings)
        citations = build_citations(self._sessions, context.slots)
        answer, validation_error, usage = await self._generate_validated(run, context)
        if validation_error is not None:
            # 展示合法来源供用户查看，不输出未校验答案
            return self._finish(
                run, result, status="answer_validation_failed", answer=None,
                citations=citations, usage=usage, error_code=validation_error,
            )
        return self._finish(
            run, result, status="answered", answer=answer, citations=citations, usage=usage
        )

    async def stream_ask(
        self,
        *,
        kb_id: int,
        principal,
        question: str,
        history: list[dict] | None = None,
        top_k: int = 6,
        conversation_id: int | None = None,
    ):
        """流式问答：meta → citations → delta* → done（或 notice / error）。

        检索、证据门槛与修订号复核在流开始前完成；生成阶段逐片转发。
        """
        run = self._open_run(
            kb_id=kb_id,
            principal=principal,
            question=question,
            top_k=top_k,
            conversation_id=conversation_id,
        )
        yield event("meta", {"request_id": run.request_id, "kb_id": kb_id})

        result = await self._retrieve(run, principal, history)
        if result.status in ("clarification_required", "insufficient_evidence"):
            yield end_without_answer(self, run, result)
            return
        if self._state_changed(run):  # 流开始前复核修订号
            yield end_stale(self, run, result)
            return

        context = build_context(build_slots(result.evidence), question, history, self._settings)
        citations = build_citations(self._sessions, context.slots)
        yield event(
            "citations",
            {"citations": [c.to_payload(include_chunk_ids=True) for c in citations]},
        )
        async for piece in stream_generation(self, run, result, context, citations):
            yield piece

    # -------------------------------------------------------------- 链路步骤

    def _open_run(
        self,
        *,
        kb_id: int,
        principal,
        question: str,
        top_k: int,
        conversation_id: int | None,
    ) -> QaRun:
        """读取知识库并固定本次问答的修订号（此后所有输出都以此为准）。"""
        with self._sessions() as session:
            kb = session.get(KbCollection, kb_id)
            if not is_live_kb(kb, principal.tenant_id):
                raise NotFound("知识库不存在")
            expected_state = snapshot_state(kb)
        return QaRun(
            request_id=f"qa_{uuid.uuid4().hex}",
            started=time.monotonic(),
            kb_id=kb_id,
            tenant_id=principal.tenant_id,
            user_id=principal.user_id,
            question=question,
            top_k=top_k,
            expected_state=expected_state,
            conversation_id=conversation_id,
        )

    async def _retrieve(
        self, run: QaRun, principal, history: list[dict] | None
    ) -> RetrievalResult:
        return await self._retrieval.retrieve(
            kb_id=run.kb_id,
            tenant_id=run.tenant_id,
            question=run.question,
            history=history,
            top_k=run.top_k,
            principal=principal,
        )

    async def _generate_validated(
        self, run: QaRun, context
    ) -> tuple[str | None, str | None, TokenUsage]:
        """生成并做引用校验；不通过则重生成一次，返回最终文本与失败原因。"""
        answer: str | None = None
        validation_error: str | None = None
        usage = TokenUsage()
        for _attempt in range(MAX_GENERATION_ATTEMPTS):
            chat_result = await self._chat.generate(
                system_prompt=SYSTEM_PROMPT,
                user_payload=context.user_payload,
                budget_scope_id="qa",
            )
            usage = chat_result.usage
            answer = chat_result.content
            validation = validate_answer(answer, context.valid_source_ids)
            if validation.ok:
                return answer, None, usage
            validation_error = validation.error_code
            logger.warning(
                "qa=%s 答案校验未通过（%s），最多重生成一次",
                run.request_id,
                validation.error_code,
            )
        return answer, validation_error, usage

    def _state_changed(self, run: QaRun) -> bool:
        """修订号是否已变化：索引发布、数据变更或授权变更任一发生即视为过期。"""
        with self._sessions() as session:
            kb = session.get(KbCollection, run.kb_id)
            current = snapshot_state(kb)
        return current != run.expected_state

    def _finish(
        self,
        run: QaRun,
        result: RetrievalResult,
        *,
        status: str,
        answer: str | None,
        citations: list[CitationInfo] | None = None,
        usage: TokenUsage | None = None,
        error_code: str | None = None,
    ) -> QaOutcome:
        """输出前复核修订号，随后写审计三表。"""
        citations = citations or []
        usage = usage or TokenUsage()
        if self._state_changed(run):
            self._audit(
                run, result, status="stale_index", answer=None,
                error_code=STALE_CODE, citations=[], usage=usage,
            )
            raise Conflict(STALE_MESSAGE)

        self._audit(
            run, result, status=status, answer=answer, error_code=error_code,
            citations=citations, usage=usage,
        )
        return QaOutcome(
            request_id=run.request_id,
            status=status,
            answer=answer,
            index_id=result.index_id,
            retrieval_mode=result.mode,
            citations=citations,
            error_code=error_code,
            usage=usage,
        )

    def _audit(
        self,
        run: QaRun,
        result: RetrievalResult,
        *,
        status: str,
        answer: str | None,
        error_code: str | None,
        citations: list[CitationInfo],
        usage: TokenUsage,
    ) -> None:
        write_qa_audit(
            self._sessions,
            run,
            result,
            self._settings,
            status=status,
            answer=answer,
            error_code=error_code,
            citations=citations,
            usage=usage,
        )

    def _done_payload(
        self,
        run: QaRun,
        result: RetrievalResult,
        *,
        status: str,
        answer: str | None,
        citations: list[CitationInfo],
    ) -> dict:
        return {
            "status": status,
            "answer": answer,
            "citations": [c.to_payload() for c in citations],
            "mode": result.mode,
            "request_id": run.request_id,
            "latency_ms": run.latency_ms(),
        }
