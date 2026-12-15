"""按原文顺序切块。章节决定边界，段落长度和重叠由 SentencePacker 处理。"""

from __future__ import annotations

from collections.abc import Iterator
from itertools import chain, groupby

from app.core.config import Settings
from app.nlp.chunk_packer import ChunkPiece, SentencePacker
from app.schemas.contracts import ParsedDocument, TextBlock

__all__ = ["ChunkPiece", "chunk_document"]


def chunk_document(parsed: ParsedDocument, settings: Settings) -> list[ChunkPiece]:
    """每遇到标题就结束上一节，避免短段落跨章节合并。"""
    pieces: list[ChunkPiece] = []
    headings: list[tuple[int, str]] = []
    packer = SentencePacker([], settings)

    for table_no, blocks in groupby(parsed.blocks, key=_table_number):
        if table_no is not None:
            _add_table(packer, blocks)
            continue

        for block in blocks:
            if block.kind == "heading" and block.level:
                pieces.extend(packer.close())
                while headings and headings[-1][0] >= block.level:
                    headings.pop()
                headings.append((block.level, block.text))
                packer = SentencePacker([title for _, title in headings], settings)
            elif block.text.strip():
                packer.add_paragraph(block.text, block.locator)

    pieces.extend(packer.close())
    return pieces


def _table_number(block: TextBlock) -> int | None:
    if block.kind == "table_row" and block.table is not None:
        return block.table.table_no
    return None


def _add_table(packer: SentencePacker, blocks: Iterator[TextBlock]) -> None:
    """同表的连续行共用首行的表头和定位，行号沿用原始编号。"""
    first = next(blocks)
    table = first.table
    assert table is not None
    lines = [f"表格{table.table_no} 表头：{' | '.join(table.headers)}"]
    for block in chain((first,), blocks):
        row = block.table
        assert row is not None
        lines.append(f"第{row.row_no}行：{' | '.join(row.row)}")
    packer.add_table("\n".join(lines), first.locator)
