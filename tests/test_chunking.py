"""文档切块和分批入库的顺序、定位与向量对应关系。"""

from unittest.mock import Mock

import numpy as np
from sqlalchemy import select

from app.db.models import KbChunk, KbEmbedding, KbIndex
from app.indexing.chunk_store import DraftRow, insert_chunks
from app.nlp.chunker import chunk_document
from app.schemas.contracts import ChunkDraft, ParsedDocument, TableInfo, TextBlock


def test_sections_and_contiguous_table_rows(settings):
    def row(number, table, position):
        return TextBlock(
            block_no=number, kind="table_row", text=str(number), locator={"row": position},
            table=TableInfo(table_no=table, row_no=position, headers=["金额"], row=[str(number)]),
        )

    document = ParsedDocument(fmt="docx", title="示例", blocks=[
        TextBlock(block_no=1, kind="paragraph", text="前言"),
        TextBlock(block_no=2, kind="heading", level=1, text="费用"),
        TextBlock(block_no=3, kind="heading", level=3, text="交通"),
        row(4, 1, 1), row(5, 1, 3), row(6, 2, 1),
        TextBlock(block_no=7, kind="paragraph", text="备注"),
        row(8, 2, 2),
        TextBlock(block_no=9, kind="heading", level=2, text="住宿"),
        TextBlock(block_no=10, kind="code", text="标准"),
    ])
    pieces = chunk_document(document, settings)
    assert [p.content for p in pieces] == [
        "前言", "表格1 表头：金额\n第1行：4\n第3行：5", "表格2 表头：金额\n第1行：6",
        "备注", "表格2 表头：金额\n第2行：8", "标准",
    ]
    assert pieces[0].title_path == []
    assert all(p.title_path == ["费用", "交通"] for p in pieces[1:5])
    assert pieces[-1].title_path == ["费用", "住宿"]
    assert [p.locators[0]["row"] for p in pieces if p.is_table] == [1, 1, 2]


def test_chunk_vectors_across_batches(sessions, monkeypatch):
    monkeypatch.setattr("app.indexing.chunk_store.EMBED_BATCH_ROWS", 2)
    with sessions() as session:
        session.add(KbIndex(
            id=1, kb_id=1, source_revision=0, status="building", embedding_model="test",
            embedding_dim=1024, pipeline_version="test", config_json={}, manifest_json={},
        ))
        session.commit()
    rows = [
        DraftRow(version, version, ChunkDraft(content=text, search_text=text, embedding_input=text))
        for version, text in [(1, "甲"), (1, "乙"), (1, "丙"), (2, "丁"), (2, "戊")]
    ]
    lease = Mock()
    vectors = np.eye(len(rows), 1024, dtype=np.float32)
    insert_chunks(sessions, 1, rows, vectors, lease)
    assert lease.renew.call_count == 2
    with sessions() as session:
        stored = session.execute(
            select(KbChunk, KbEmbedding.embedding).join(KbEmbedding).order_by(KbChunk.id)
        ).all()
    assert [chunk.chunk_no for chunk, _ in stored] == [0, 1, 2, 0, 1]
    for row, expected, (chunk, vector) in zip(rows, vectors, stored, strict=True):
        assert chunk.content == row.draft.content
        np.testing.assert_array_equal(vector, expected)
