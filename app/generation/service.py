"""问答编排。两种输出方式共用检索、证据裁剪、引用和审计。

普通问答可在引用校验失败时重试一次。流式回答已推送给用户，只提示校验结果。
两种方式都在结束前复核索引和权限，流式还会在发出引用前额外检查一次。
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator

from sqlalchemy.orm import sessionmaker

from app.core.auth import Principal
from app.core.config import Settings, get_settings
from app.core.errors import AppError, Conflict, NotFound
from app.db.kb_state import is_live_kb, snapshot_state
from app.db.models import KbCollection
from app.db.session import SessionLocal
from app.gateways.chat import ChatGateway, ChatResult
from app.gateways.client import TokenUsage
from app.gateways.mock import MockChatGateway
from app.generation.audit import write_qa_audit
from app.generation.citations import build_citations
from app.generation.context import ContextBuild, build_context, build_slots
from app.generation.prompts import SYSTEM_PROMPT
from app.generation.run import CitationInfo, QaOutcome, QaRun
from app.generation.status import INSUFFICIENT_ANSWER, STALE_CODE, STALE_MESSAGE
from app.generation.streaming import VALIDATION_NOTICE, citations_event, done_event, event
from app.generation.validator import validate_answer
from app.retrieval.service import RetrievalResult, RetrievalService

logger = logging.getLogger(__name__)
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
        principal: Principal,
        question: str,
        history: list[dict] | None = None,
        top_k: int = 6,
        conversation_id: int | None = None,
    ) -> QaOutcome:
        """完整生成并校验。两次校验都失败时只返回来源。"""
        run = self._open_run(kb_id, principal, question, top_k, conversation_id)
        result = await self._retrieve(run, principal, history)
        if early := self._finish_without_generation(run, result):
            return early

        context, citations = self._prepare_context(run, result, history)
        response, error = await self._generate_validated(run, context)
        return self._finish(
            run, result,
            status="answer_validation_failed" if error else "answered",
            answer=None if error else response.content,
            citations=citations, usage=response.usage, error_code=error,
        )

    async def stream_ask(
        self,
        *,
        kb_id: int,
        principal: Principal,
        question: str,
        history: list[dict] | None = None,
        top_k: int = 6,
        conversation_id: int | None = None,
    ) -> AsyncIterator[dict]:
        """先发请求编号，再检索。引用先于正文发出，最后报告校验结果。"""
        run = self._open_run(kb_id, principal, question, top_k, conversation_id)
        yield event("meta", {"request_id": run.request_id, "kb_id": kb_id})
        result = await self._retrieve(run, principal, history)
        if early := self._finish_without_generation(run, result):
            yield done_event(early)
            return
        if self._record_if_stale(run, result):
            yield event("error", {"code": STALE_CODE, "message": STALE_MESSAGE})
            return

        context, citations = self._prepare_context(run, result, history)
        yield citations_event(citations)
        parts: list[str] = []
        try:
            async for piece in self._chat.generate_stream(
                system_prompt=SYSTEM_PROMPT, user_payload=context.user_payload, budget_scope_id="qa"
            ):
                if text := piece["delta"]:
                    parts.append(text)
                    yield event("delta", {"text": text})
        except AppError as exc:
            # 流中断时只记录已经发出的文本，不再生成或发送 done。
            self._finish(
                run, result, status="generation_failed", answer="".join(parts) or None,
                error_code=exc.code, citations=citations,
            )
            yield event("error", {"code": exc.code, "message": exc.message})
            return

        answer = "".join(parts).strip()
        validation = validate_answer(answer, context.valid_source_ids)
        if not validation.ok:
            logger.warning("qa=%s 流式答案校验未通过（%s）", run.request_id, validation.error_code)
            yield event("notice", {"code": validation.error_code, "message": VALIDATION_NOTICE})
        outcome = self._finish(
            run, result,
            status="answered" if validation.ok else "answer_validation_failed",
            answer=answer or None, citations=citations, error_code=validation.error_code,
            usage=TokenUsage(total_tokens=len(answer)),
        )
        yield done_event(outcome, latency_ms=run.latency_ms())

    def _open_run(
        self,
        kb_id: int,
        principal: Principal,
        question: str,
        top_k: int,
        conversation_id: int | None,
    ) -> QaRun:
        """固定本轮问答的索引、数据和权限修订号。"""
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
        self, run: QaRun, principal: Principal, history: list[dict] | None
    ) -> RetrievalResult:
        return await self._retrieval.retrieve(
            kb_id=run.kb_id, tenant_id=run.tenant_id, question=run.question,
            history=history, top_k=run.top_k, principal=principal,
        )

    def _finish_without_generation(self, run: QaRun, result: RetrievalResult) -> QaOutcome | None:
        """需要澄清时不附答案，证据不足时返回固定说明。"""
        if result.status == "clarification_required":
            return self._finish(run, result, status=result.status)
        if result.status == "insufficient_evidence":
            return self._finish(run, result, status=result.status, answer=INSUFFICIENT_ANSWER)
        return None

    def _prepare_context(
        self, run: QaRun, result: RetrievalResult, history: list[dict] | None
    ) -> tuple[ContextBuild, list[CitationInfo]]:
        """只为裁剪后实际发给模型的证据生成引用。"""
        context = build_context(build_slots(result.evidence), run.question, history, self._settings)
        return context, build_citations(self._sessions, context.slots)

    async def _generate_validated(
        self, run: QaRun, context: ContextBuild
    ) -> tuple[ChatResult, str | None]:
        for _ in range(MAX_GENERATION_ATTEMPTS):
            response = await self._chat.generate(
                system_prompt=SYSTEM_PROMPT, user_payload=context.user_payload, budget_scope_id="qa"
            )
            validation = validate_answer(response.content, context.valid_source_ids)
            if validation.ok:
                break
            logger.warning("qa=%s 答案校验未通过（%s）", run.request_id, validation.error_code)
        return response, validation.error_code

    def _record_if_stale(
        self, run: QaRun, result: RetrievalResult, usage: TokenUsage | None = None
    ) -> bool:
        """修订号变化时仅记录冲突，不能再附上旧答案或引用。"""
        with self._sessions() as session:
            current = snapshot_state(session.get(KbCollection, run.kb_id))
        if current == run.expected_state:
            return False
        stale = QaOutcome(
            request_id=run.request_id,
            status="stale_index",
            answer=None,
            index_id=result.index_id,
            retrieval_mode=result.mode,
            error_code=STALE_CODE,
            usage=usage or TokenUsage(),
        )
        write_qa_audit(self._sessions, run, stale, self._settings)
        return True

    def _finish(
        self,
        run: QaRun,
        result: RetrievalResult,
        *,
        status: str,
        answer: str | None = None,
        citations: list[CitationInfo] | None = None,
        usage: TokenUsage | None = None,
        error_code: str | None = None,
    ) -> QaOutcome:
        """交付结果前复核修订号。模型中断时只审计已发送的片段，保留原始错误。"""
        if status != "generation_failed" and self._record_if_stale(run, result, usage):
            raise Conflict(STALE_MESSAGE)
        outcome = QaOutcome(
            request_id=run.request_id,
            status=status,
            answer=answer,
            index_id=result.index_id,
            retrieval_mode=result.mode,
            citations=citations or [],
            error_code=error_code,
            usage=usage or TokenUsage(),
        )
        write_qa_audit(self._sessions, run, outcome, self._settings)
        return outcome
