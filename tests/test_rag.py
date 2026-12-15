"""检索、普通问答与流式问答的离线回归。"""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import numpy as np
import pytest
from sqlalchemy import select

from app.api import qa, retrieval
from app.db.models import KbCollection, QaCitation, QaRequest
from app.db.spaces import MAIN_SPACE_NAME
from app.gateways.budget import BudgetTracker
from app.gateways.chat import ChatGateway
from app.gateways.errors import EmbeddingUnavailable, GenerationUnavailable
from app.gateways.mock import MockChatGateway, MockEmbeddingGateway
from app.generation.service import INSUFFICIENT_ANSWER, QaService
from app.indexing.cache import ChunkRecord, IndexCacheManager, LoadedIndex
from app.retrieval.results import EvidenceBlock, RetrievalResult
from app.retrieval.service import RetrievalService


@pytest.fixture
def question(sessions, settings, monkeypatch):
    with sessions() as session:
        session.add(KbCollection(id=1, tenant_id=1, name=MAIN_SPACE_NAME, active_index_id=7))
        session.commit()
    result = RetrievalResult(
        status="ok", mode="hybrid", kb_id=1, index_id=7, terms=[], entities=[],
        query_original="报销期限", query_expanded="报销期限",
        evidence=[EvidenceBlock(8, 3, "出差", "30 日内报销。", {"page": 2}, 0.03, 0.08)],
    )
    chat = MockChatGateway(reply="30 日 [S1]")
    search = SimpleNamespace(retrieve=AsyncMock(return_value=result))
    service = QaService(search, chat, settings, session_factory=sessions)
    monkeypatch.setattr(qa, "build_qa_service", lambda: service)
    return result, chat


def _stream(client):
    response = client.post("/api/v1/qa/stream", json={"question": "报销期限"})
    assert response.status_code == 200
    events = []
    for block in response.text.strip().split("\n\n"):
        name, data = block.splitlines()
        events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return events


@pytest.mark.parametrize("status,answer", [
    ("clarification_required", None), ("insufficient_evidence", INSUFFICIENT_ANSWER),
])
def test_no_generation_without_evidence(client, question, sessions, status, answer):
    result, chat = question
    result.status = status
    response = client.post("/api/v1/qa", json={"question": "报销期限"}).json()
    assert (response["status"], response["answer"], response["citations"]) == (status, answer, [])
    meta, done = _stream(client)
    assert meta[0] == "meta"
    assert done == ("done", {"status": status, "answer": answer, "citations": [], "mode": "hybrid"})
    assert not chat.calls
    with sessions() as session:
        assert session.scalars(select(QaRequest.answer_status)).all() == [status, status]


@pytest.mark.parametrize("valid", [True, False])
def test_answer_validation_and_stream_events(client, question, sessions, valid):
    _, chat = question
    if not valid:
        chat.reply = "30 日 [S9]"
    status = "answered" if valid else "answer_validation_failed"
    body = client.post("/api/v1/qa", json={"question": "报销期限"}).json()
    assert body["status"] == status
    assert body["answer"] == (chat.reply if valid else None)
    assert body["citations"][0]["quote"] == "30 日内报销。"
    assert "chunk_id" not in body["citations"][0]
    assert len(chat.calls) == (1 if valid else 2)

    events = _stream(client)
    names = [name for name, _ in events]
    assert names == ["meta", "citations", "delta", "delta", "delta"] + (
        ["done"] if valid else ["notice", "done"]
    )
    assert len(chat.calls) == (2 if valid else 3)
    first = events[1][1]["citations"][0]
    done = events[-1][1]
    assert first == {**done["citations"][0], "chunk_id": 8, "doc_version_id": 3}
    assert "chunk_id" not in done["citations"][0]
    assert done["request_id"] == events[0][1]["request_id"]
    assert done["latency_ms"] >= 0
    assert (done["status"], done["answer"], done["mode"]) == (status, chat.reply, "hybrid")
    with sessions() as session:
        records = session.scalars(select(QaRequest).order_by(QaRequest.id)).all()
        assert [r.answer for r in records] == [body["answer"], done["answer"]]
        assert [r.error_code for r in records] == [None if valid else "invalid_citation"] * 2
        assert session.scalars(select(QaCitation.citation_id).order_by(QaCitation.id)).all() == [
            body["citations"][0]["citation_id"], first["citation_id"],
        ]


def test_revision_change_before_citations_hides_sources(client, question, sessions, monkeypatch):
    result, chat = question

    async def revoke_access(**kwargs):
        with sessions() as session:
            session.get(KbCollection, 1).acl_revision += 1
            session.commit()
        return result

    service = qa.build_qa_service()
    monkeypatch.setattr(service._retrieval, "retrieve", revoke_access)
    meta, error = _stream(client)
    assert meta[0] == "meta"
    assert error[0] == "error" and error[1]["code"] == "index_state_changed"
    assert not chat.calls
    with sessions() as session:
        request = session.scalars(select(QaRequest)).one()
        assert (request.answer_status, request.answer) == ("stale_index", None)
        assert session.scalar(select(QaCitation)) is None


def test_stream_interruption_keeps_partial_answer(client, question, sessions):
    async def interrupted(**kwargs):
        yield {"delta": "部分回答"}
        raise GenerationUnavailable()

    _, chat = question
    chat.generate_stream = interrupted
    events = _stream(client)
    assert [name for name, _ in events] == ["meta", "citations", "delta", "error"]
    assert events[-1][1]["code"] == "generation_unavailable"
    with sessions() as session:
        record = session.scalars(select(QaRequest)).one()
        assert (record.answer_status, record.answer) == ("generation_failed", "部分回答")


@pytest.mark.parametrize("fallback", [False, True])
def test_chat_stream_usage_and_fallback(settings, fallback):
    async def stream():
        choice = SimpleNamespace(delta=SimpleNamespace(content="回答"), finish_reason="stop")
        yield SimpleNamespace(choices=[choice])
        if not fallback:
            yield SimpleNamespace(choices=[], usage=SimpleNamespace(total_tokens=17))

    settings.retry_max_attempts = 1
    budget = BudgetTracker(settings)
    responses = [ValueError("stream_options"), stream()] if fallback else [stream()]
    create = AsyncMock(side_effect=responses)
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    gateway = ChatGateway(client, settings=settings, budget=budget)

    async def collect():
        output = gateway.generate_stream(system_prompt="规则", user_payload="提问")
        return [piece["delta"] async for piece in output]

    assert asyncio.run(collect()) == ["回答"]
    first = create.await_args_list[0].kwargs.copy()
    assert first.pop("stream_options") == {"include_usage": True}
    assert first["stream"] is True
    if fallback:
        assert create.await_args.kwargs == first
    assert budget.usage() == (2 if fallback else 17)


@pytest.mark.parametrize("mode", ["hybrid", "lexical_only"])
def test_debug_rankings_and_scores(client, sessions, settings, principal, mode, monkeypatch):
    with sessions() as session:
        session.add(KbCollection(id=1, tenant_id=1, name=MAIN_SPACE_NAME, active_index_id=7))
        session.commit()
    cache = IndexCacheManager(settings)
    cache.swap(LoadedIndex(
        1, 7, 1, 0, 0, chunk_ids=[8], matrix=np.ones((1, 1), dtype=np.float32),
        records={8: ChunkRecord(8, 3, "报销", "报销。", "报销", ["报销"], [], {"page": 2})},
    ))
    embedding = MockEmbeddingGateway(dim=1)
    if mode == "lexical_only":
        embedding.failures.append(EmbeddingUnavailable())
    service = RetrievalService(cache, embedding, settings)
    # 注入内存会话，保留真实的预处理、召回、重排和接口序列化。
    async def retrieve(**kwargs):
        assert kwargs["principal"] is principal
        return await service.retrieve(session_factory=sessions, **kwargs)

    offline = SimpleNamespace(retrieve=retrieve)
    monkeypatch.setattr(retrieval, "build_retrieval_service", lambda: offline)
    response = client.post("/api/v1/retrieval/debug", json={"question": "报销 30%"})
    assert response.status_code == 200
    data = response.json()
    assert (data["status"], data["mode"], data["index_id"]) == ("ok", mode, 7)
    assert ["percent", "30%"] in data["entities"]
    assert data["lexical"][0]["cosine"] is None
    if mode == "hybrid":
        assert data["vector"][0]["cosine"] == data["vector"][0]["score"]
    else:
        assert data["vector"] == []
    block, = data["evidence"]
    assert block["source_locator"] == {"page": 2}
    assert block["rrf_score"] == data["fused"][0]["score"]
    assert block["rerank_score"] == data["reranked"][0]["score"] > block["rrf_score"]
    assert data["gate"]["has_candidates"]
