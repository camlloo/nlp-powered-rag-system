"""TXT 解析：纯文本按空行分段，最简单也最不容易出错的一种。

编码先试 UTF-8，不行就用配置的回退编码（默认 gb18030），
最后实际用了哪个编码会记进解析结果，方便排查乱码问题。
"""

from __future__ import annotations

from app.core.config import Settings
from app.core.errors import NeedsReview
from app.schemas.contracts import ParsedDocument, TextBlock


def parse_txt(payload: bytes, title: str, settings: Settings) -> ParsedDocument:
    """解析纯文本：按空行分段，块定位记起始行号，空段落跳过。"""
    text, encoding = _decode(payload, settings.fallback_encoding)
    blocks: list[TextBlock] = []
    block_no = 0
    line_cursor = 1
    for para in _paragraphs(text):
        if not para.strip():
            # 空段不产块，但行号要照常往后走，后续块的定位才准
            line_cursor += para.count("\n") + 1
            continue
        block_no += 1
        blocks.append(
            TextBlock(
                block_no=block_no,
                kind="paragraph",
                text=para.strip("\n"),
                locator={"type": "txt", "line": line_cursor},
            )
        )
        line_cursor += para.count("\n") + 1
    return ParsedDocument(fmt="txt", title=title, blocks=blocks, encoding=encoding)


def _decode(payload: bytes, fallback: str) -> tuple[str, str]:
    """先试 UTF-8，失败按回退编码再试；都不行转 needs_review 让人工看。"""
    try:
        return payload.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        return payload.decode(fallback), fallback
    except (UnicodeDecodeError, LookupError) as exc:
        raise NeedsReview(f"无法按 UTF-8 或 {fallback} 解码文本") from exc


def _paragraphs(text: str) -> list[str]:
    """按空行分段，保留段内换行。"""
    return text.split("\n\n")
