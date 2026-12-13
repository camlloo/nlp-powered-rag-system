"""Markdown 解析：逐行认结构——标题、代码块、普通段落（含列表）。

不引入额外解析库，就三条规则：

- # 开头是标题，# 的个数是层级，切块时靠它拼标题路径；
- ``` 或 ~~~ 围起来的是代码块，内容一个字不动地保留；
- 其余连续的行拼成一段：列表行只和列表行相连（编号原样保留），
  碰到空行、标题、代码围栏就断段。

文档里第一个一级标题会被当作整篇文档的标题。
"""

from __future__ import annotations

import re

from app.core.config import Settings
from app.schemas.contracts import ParsedDocument, TextBlock

HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
LIST_RE = re.compile(r"^\s*(?:[-*+]|\d+[.、)]|（?\d+）)\s+")
_FENCES = ("```", "~~~")


def parse_markdown(payload: bytes, title: str, settings: Settings) -> ParsedDocument:
    """主循环：逐行认出代码块 / 标题 / 段落，直到文件结束。"""
    lines = _decode(payload).splitlines()
    blocks: list[TextBlock] = []
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if not stripped:
            i += 1
        elif stripped.startswith(_FENCES):
            i = _code_block(lines, i, blocks)
        elif heading := HEADING_RE.match(stripped):
            _heading(heading, i, blocks)
            i += 1
        else:
            i = _paragraph(lines, i, blocks)
    first_h1 = next(
        (block.text for block in blocks if block.kind == "heading" and block.level == 1), None
    )
    return ParsedDocument(fmt="markdown", title=first_h1 or title, blocks=blocks)


def _code_block(lines: list[str], start: int, blocks: list[TextBlock]) -> int:
    """收集围栏代码块（起始行下标为 start），返回下一行的下标。"""
    fence = lines[start].strip()[:3]
    code_lines: list[str] = []
    end = start + 1
    while end < len(lines) and not lines[end].strip().startswith(fence):
        code_lines.append(lines[end])
        end += 1
    _add_block(blocks, "code", "\n".join(code_lines), {"type": "markdown", "line": start + 1})
    return end + 1  # 跳过闭合围栏


def _heading(match: re.Match, start: int, blocks: list[TextBlock]) -> None:
    """标题块：# 的个数即层级，定位记原文行号。"""
    _add_block(
        blocks, "heading", match.group(2), {"type": "markdown", "line": start + 1},
        level=len(match.group(1)),
    )


def _paragraph(lines: list[str], start: int, blocks: list[TextBlock]) -> int:
    """把连续的普通行（或列表行）聚成一段，返回下一行的下标。"""
    is_list = bool(LIST_RE.match(lines[start]))
    group = [lines[start].rstrip()]
    end = start + 1
    while end < len(lines) and _continues_paragraph(lines[end], is_list):
        group.append(lines[end].rstrip())
        end += 1
    _add_block(blocks, "paragraph", "\n".join(group), {"type": "markdown", "line": start + 1})
    return end


def _continues_paragraph(line: str, is_list: bool) -> bool:
    """遇到空行、标题或代码围栏，或列表属性改变时，段落结束。"""
    stripped = line.strip()
    if not stripped or HEADING_RE.match(stripped) or stripped.startswith(_FENCES):
        return False
    return is_list == bool(LIST_RE.match(line))


def _add_block(
    blocks: list[TextBlock], kind: str, text: str, locator: dict, level: int | None = None
) -> None:
    """追加一个块，块号自动排（= 当前块数 + 1）。"""
    blocks.append(
        TextBlock(block_no=len(blocks) + 1, kind=kind, text=text, level=level, locator=locator)
    )


def _decode(payload: bytes) -> str:
    """按 UTF-8 解码，坏字节替换成占位符，不让个别乱码中断整个解析。"""
    return payload.decode("utf-8", errors="replace")
