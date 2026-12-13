"""装填：把同一小节里的句子装进目标长度的块。

- 目标长度 CHUNK_MAX_CHARS、硬上限 CHUNK_HARD_MAX_CHARS，都把重叠计入；
- 块满后取尾部完整句子作为下一块的开头（约 80 至 120 字）；
- 表格不参与句子装填：整组不超限则单块，超限按行拆分并重复表头；
- 不足 CHUNK_MIN_CHARS 的片段在同小节内合并。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.core.config import Settings
from app.nlp.sentence import split_sentences

OVERLAP_MIN = 80
OVERLAP_MAX = 120
# 超长句的次级切分边界：目标窗口内最靠后的一个分隔符
_SECONDARY_SEPARATORS = ("，", "、", "：", ";", ",", " ")


@dataclass
class ChunkPiece:
    title_path: list[str]
    content: str
    locators: list[dict] = field(default_factory=list)
    is_table: bool = False


class SentencePacker:
    """把一个同小节内的句子依序装进块，相邻块之间保留完整句子的重叠。"""

    def __init__(self, title_path: list[str], settings: Settings) -> None:
        self.target = settings.chunk_max_chars
        self.hard_max = settings.chunk_hard_max_chars
        self.min_chars = settings.chunk_min_chars
        self.overlap = min(max(settings.chunk_overlap_chars, OVERLAP_MIN), OVERLAP_MAX)
        self._title_path = title_path
        self.pieces: list[ChunkPiece] = []
        # 当前块：每项一条句子，可带 \n 前缀保持段落结构
        self._parts: list[str] = []
        self._locators: list[dict] = []
        self._length = 0

    def add_paragraph(self, text: str, locator: dict) -> None:
        """加入一个文本块（换行分隔的各行各算一段）。"""
        for paragraph in (p for p in text.split("\n") if p.strip()):
            for sent_idx, sent in enumerate(_bounded_sentences(paragraph, self.target)):
                self._add_sentence(sent, starts_paragraph=sent_idx == 0, locator=locator)

    def add_table(self, text: str, locator: dict) -> None:
        """表格不参与句子装填：先结清当前块，再整组加入。"""
        self.flush()
        self.pieces.extend(
            _table_pieces(self._title_path, text, locator, self.target, self.hard_max)
        )

    def flush(self) -> None:
        """把已装进的句子结成一个块。"""
        if self._parts:
            self.pieces.append(
                ChunkPiece(list(self._title_path), _join_parts(self._parts), self._locators.copy())
            )
            self._parts, self._locators, self._length = [], [], 0

    def close(self) -> list[ChunkPiece]:
        """结清当前块，并合并过短的片段。"""
        self.flush()
        return merge_short_pieces(self.pieces, self.min_chars, self.hard_max)

    def _add_sentence(self, sent: str, *, starts_paragraph: bool, locator: dict) -> None:
        # 句子前缀（\n 或拼接空格）保守按 1 字符计入长度
        if self._parts and self._length + len(sent) + 1 > self.target:
            self._carry_overlap(sent)
        if self._parts and self._length + len(sent) + 1 > self.hard_max:
            self.flush()
        prefix = ""
        if self._parts:
            prefix = "\n" if starts_paragraph else _glue(self._parts[-1], sent)
        self._parts.append(prefix + sent)
        self._length += len(prefix) + len(sent)
        if not self._locators or self._locators[-1] != locator:
            self._locators.append(locator)

    def _carry_overlap(self, sent: str) -> None:
        """块满：先结清，再把尾部完整句子带入新块作重叠；带入后仍装不下则放弃重叠。"""
        tail = _tail_overlap(self._parts, self.overlap)
        self.flush()
        if not tail:
            return
        self._parts = list(tail)
        self._length = len(_join_parts(self._parts))
        self._locators = [self.pieces[-1].locators[0]]
        if self._length + len(sent) + 1 > self.hard_max:
            self.flush()


def merge_short_pieces(
    pieces: list[ChunkPiece], min_chars: int, hard_max: int
) -> list[ChunkPiece]:
    """不足 min_chars 的片段并入上一块（表格块不参与，硬上限不突破）。"""
    merged: list[ChunkPiece] = []
    for piece in pieces:
        prev = merged[-1] if merged else None
        if _can_absorb(prev, piece, min_chars, hard_max):
            prev.content = f"{prev.content}\n{piece.content}"
            prev.locators.extend(piece.locators)
        else:
            merged.append(piece)
    return merged


def _can_absorb(prev: ChunkPiece | None, piece: ChunkPiece, min_chars: int, hard_max: int) -> bool:
    if prev is None or piece.is_table or prev.is_table:
        return False
    return (
        len(piece.content) < min_chars
        and len(prev.content) + len(piece.content) + 1 <= hard_max
    )


def _table_pieces(
    title_path: list[str], text: str, locator: dict, target: int, hard_max: int
) -> list[ChunkPiece]:
    """表格组装填：整组不超限则单块；超限按行拆分并重复表头。"""
    whole = ChunkPiece(list(title_path), text, [locator], is_table=True)
    if len(text) <= hard_max:
        return [whole]
    header, *rows = text.split("\n")
    out: list[ChunkPiece] = []
    buf = [header]
    size = len(header)
    for row in rows:
        if size + len(row) + 1 > target and len(buf) > 1:
            out.append(ChunkPiece(list(title_path), "\n".join(buf), [locator], is_table=True))
            buf, size = [header], len(header)
        buf.append(row)
        size += len(row) + 1
    out.append(ChunkPiece(list(title_path), "\n".join(buf), [locator], is_table=True))
    return out


def _bounded_sentences(text: str, target: int) -> list[str]:
    """分句；超长句按次级边界切分，最终以硬长度兜底。"""
    return [part for sent in split_sentences(text) for part in _split_long(sent, target)]


def _split_long(sent: str, target: int) -> list[str]:
    if len(sent) <= target:
        return [sent]
    parts: list[str] = []
    start = 0
    while start < len(sent):
        window = sent[start : start + target]
        if start + target >= len(sent):
            parts.append(window)
            break
        cut = max(window.rfind(sep) for sep in _SECONDARY_SEPARATORS)
        if cut <= 0:
            cut = target - 1
        parts.append(sent[start : start + cut + 1])
        start += cut + 1
    return parts


def _tail_overlap(parts: list[str], overlap: int) -> list[str]:
    """取尾部完整句子作重叠，总量不超过 overlap；单句即超限时放弃重叠。"""
    taken: list[str] = []
    total = 0
    for part in reversed(parts):
        if total + len(part) > overlap:
            break
        taken.insert(0, part)
        total += len(part)
        if total >= OVERLAP_MIN:
            return taken
    return taken


def _join_parts(parts: list[str]) -> str:
    out = ""
    for part in parts:
        out = part if not out else out + _glue(out, part) + part
    return out


def _glue(prev: str, nxt: str) -> str:
    """中英文拼接修正：前尾与后首均为 ASCII 字母/数字时补空格。"""
    if not prev or not nxt:
        return ""
    if _is_ascii_alnum(prev[-1]) and _is_ascii_alnum(nxt.lstrip()[0] if nxt.strip() else ""):
        return " "
    return ""


def _is_ascii_alnum(ch: str) -> bool:
    return ("a" <= ch <= "z") or ("A" <= ch <= "Z") or ("0" <= ch <= "9")
