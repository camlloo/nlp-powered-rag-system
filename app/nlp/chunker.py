"""规则切块：先按标题层级切小节，再把小节内容装填成块。

- 按"文档标题 -> 一级标题 -> 二级标题 -> 段落 -> 句子"自上而下划分，不跨章节拼接；
- 列表保留编号与引导句；
- 表格按"表名、表头、当前行"转换为文本，每块只含同一张表的少量行。

长度目标、句子重叠与短片段合并见 chunk_packer.py。
"""

from __future__ import annotations

from app.core.config import Settings
from app.nlp.chunk_packer import ChunkPiece, SentencePacker
from app.schemas.contracts import ParsedDocument, TextBlock

__all__ = ["ChunkPiece", "chunk_document"]

# 装填单元：(文本, 原文定位, 是否表格)
_Unit = tuple[str, dict, bool]


def chunk_document(parsed: ParsedDocument, settings: Settings) -> list[ChunkPiece]:
    pieces: list[ChunkPiece] = []
    for title_path, blocks in _build_sections(parsed):
        pieces.extend(_chunk_section(title_path, _units_from_blocks(blocks), settings))
    return pieces


def _build_sections(parsed: ParsedDocument) -> list[tuple[list[str], list[TextBlock]]]:
    """按标题层级切分小节；标题路径不含文档标题（文档标题单独入 embedding 前缀）。"""
    sections: list[tuple[list[str], list[TextBlock]]] = []
    stack: list[tuple[int, str]] = []
    current_path: list[str] = []
    current: list[TextBlock] = []

    def close() -> None:
        if current:
            sections.append((list(current_path), current.copy()))

    for block in parsed.blocks:
        if block.kind == "heading" and block.level:
            close()
            current = []
            while stack and stack[-1][0] >= block.level:
                stack.pop()
            stack.append((block.level, block.text))
            current_path = [text for _, text in stack]
        else:
            current.append(block)
    close()
    return sections


def _chunk_section(
    title_path: list[str], units: list[_Unit], settings: Settings
) -> list[ChunkPiece]:
    packer = SentencePacker(title_path, settings)
    for text, locator, is_table in units:
        if is_table:
            packer.add_table(text, locator)
        else:
            packer.add_paragraph(text, locator)
    return packer.close()


def _units_from_blocks(blocks: list[TextBlock]) -> list[_Unit]:
    """小节内块转装填单元：连续表格行按组格式化，段落与代码原样。"""
    units: list[_Unit] = []
    i = 0
    while i < len(blocks):
        block = blocks[i]
        if _is_table_row(block):
            table_no = block.table.table_no
            rows: list[tuple[int, list[str]]] = []
            while i < len(blocks) and _in_table(blocks[i], table_no):
                rows.append((blocks[i].table.row_no, blocks[i].table.row))
                i += 1
            units.append((_format_table(table_no, block.table.headers, rows), block.locator, True))
            continue
        if block.text.strip():
            units.append((block.text, block.locator, False))
        i += 1
    return units


def _is_table_row(block: TextBlock) -> bool:
    return block.kind == "table_row" and bool(block.table)


def _in_table(block: TextBlock, table_no: int) -> bool:
    """块是否是指定编号表格的行。"""
    return _is_table_row(block) and block.table.table_no == table_no


def _format_table(table_no: int, headers: list[str], rows: list[tuple[int, list[str]]]) -> str:
    header = " | ".join(headers) if headers else ""
    lines = [f"表格{table_no} 表头：{header}"]
    for row_no, row in rows:
        lines.append(f"第{row_no}行：{' | '.join(row)}")
    return "\n".join(lines)
