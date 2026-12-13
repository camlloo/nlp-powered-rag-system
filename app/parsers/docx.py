"""DOCX 解析：按文档 XML 的真实顺序遍历段落和表格。

一条红线：必须按 body XML 的实际顺序读——段落和表格在文档里怎么交错
就怎么处理，不能先把所有段落读完再读表格，否则顺序一乱、引用定位全错。
DOCX 没有可靠的页码，引用定位用段落号和表格行号，不伪造页码。
标题靠样式名识别（"Heading 1" 或 "标题 1"），第一个一级标题当文档标题。
"""

from __future__ import annotations

import io
import re

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.core.config import Settings
from app.core.errors import NeedsReview
from app.parsers.base import check_zip_expansion
from app.schemas.contracts import ParsedDocument, TableInfo, TextBlock

HEADING_STYLE_RE = re.compile(r"^(?:Heading|标题)\s*(\d)", re.IGNORECASE)


def parse_docx(payload: bytes, title: str, settings: Settings) -> ParsedDocument:
    """主循环：段落和表格按 XML 顺序处理，各自成块。"""
    check_zip_expansion(payload, settings)  # 先防 zip 炸弹
    document = _open(payload)
    blocks: list[TextBlock] = []
    table_no = 0
    for item in _iter_block_items(document):
        if isinstance(item, Paragraph):
            block = _paragraph_block(item, len(blocks) + 1)
            if block:
                blocks.append(block)
        elif isinstance(item, Table):
            table_no += 1
            blocks.extend(_table_blocks(item, table_no, len(blocks) + 1))
    first_h1 = next(
        (block.text for block in blocks if block.kind == "heading" and block.level == 1), None
    )
    return ParsedDocument(fmt="docx", title=first_h1 or title, blocks=blocks)


def _open(payload: bytes) -> Document:
    """打开 DOCX；python-docx 抛的任何异常都转成可解释的 needs_review。"""
    try:
        return Document(io.BytesIO(payload))
    except Exception as exc:  # noqa: BLE001  任何 python-docx 异常都转为可解释失败
        raise NeedsReview(f"DOCX 解析失败：{exc.__class__.__name__}") from exc


def _iter_block_items(document: Document):
    """按 body XML 真实顺序产出段落与表格（不得按类型分批读取）。"""
    for child in document.element.body.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, document)
        elif child.tag == qn("w:tbl"):
            yield Table(child, document)


def _paragraph_block(paragraph: Paragraph, block_no: int) -> TextBlock | None:
    """非空段落成块；空段落不占块号，保证定位连续。"""
    text = paragraph.text.strip()
    if not text:
        return None
    level = _heading_level(paragraph)
    return TextBlock(
        block_no=block_no,
        kind="heading" if level else "paragraph",
        text=text,
        level=level,
        locator={"type": "docx", "paragraph": block_no},
    )


def _table_blocks(table: Table, table_no: int, first_block_no: int) -> list[TextBlock]:
    """表格逐行成块（首行是表头）；空表不产块但仍占用表格编号。"""
    rows = table.rows
    if not rows:
        return []
    headers = [cell.text.strip() for cell in rows[0].cells]
    blocks: list[TextBlock] = []
    for row_no, row in enumerate(rows[1:], start=1):
        cells = [cell.text.strip() for cell in row.cells]
        if not any(cells):
            continue  # 整行空白单元格跳过
        block_no = first_block_no + len(blocks)
        blocks.append(
            TextBlock(
                block_no=block_no,
                kind="table_row",
                text=" | ".join(cells),
                locator={"type": "docx", "paragraph": block_no, "row": row_no},
                table=TableInfo(
                    table_no=table_no, row_no=row_no, headers=headers, row=cells
                ),
            )
        )
    return blocks


def _heading_level(paragraph: Paragraph) -> int | None:
    """从样式名提取标题层级（Heading 2 / 标题 2 都算 2 级），最深算到 6 级。"""
    style = paragraph.style
    if style is None:
        return None
    matched = HEADING_STYLE_RE.match(style.name or "")
    if matched:
        return min(int(matched.group(1)), 6)
    return None
