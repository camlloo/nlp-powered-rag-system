"""装填：把一个章节里的句子装进目标长度的块，块与块之间接上重叠。

像装箱作业：目标长度 CHUNK_MAX_CHARS，硬上限 CHUNK_HARD_MAX_CHARS，
两条线都得守。规则：

- 一句一句装，装不下就结块，再把上一块尾部完整句子（约 80~120 字）
  搬到下一块开头当"重叠"——检索命中下一块时，上一块的结尾语境还在；
- 重叠也算长度；搬过来还是装不下就放弃重叠，别硬塞；
- 表格不参与句子装填：整表不超限就单块，超限按行拆、每块重复表头；
- 最后不到 CHUNK_MIN_CHARS 的小块并进前一块（同样不破硬上限）。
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
    """一块切好的内容：标题路径 + 正文 + 来源定位；is_table 标记表格块。"""

    title_path: list[str]
    content: str
    locators: list[dict] = field(default_factory=list)
    is_table: bool = False


class SentencePacker:
    """一个章节一个装填器：句子进、块出，当前装到哪了都记在实例里。"""

    def __init__(self, title_path: list[str], settings: Settings) -> None:
        self.target = settings.chunk_max_chars
        self.hard_max = settings.chunk_hard_max_chars
        self.min_chars = settings.chunk_min_chars
        # 配置的重叠长度夹在 80~120 之间
        self.overlap = min(max(settings.chunk_overlap_chars, OVERLAP_MIN), OVERLAP_MAX)
        self._title_path = title_path
        self.pieces: list[ChunkPiece] = []
        # 当前块：每项一条句子，可带 \n 前缀保持段落结构
        self._parts: list[str] = []
        self._locators: list[dict] = []
        self._length = 0

    def add_paragraph(self, text: str, locator: dict) -> None:
        """加一个文本块：按换行拆段，逐句装填。"""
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
        """结清当前块，并把过短的片段合并掉。"""
        self.flush()
        return merge_short_pieces(self.pieces, self.min_chars, self.hard_max)

    def _add_sentence(self, sent: str, *, starts_paragraph: bool, locator: dict) -> None:
        """装一句：先看要不要结块搬重叠，再看会不会破硬上限，然后入块。"""
        # 句子前缀（\n 或拼接空格）保守按 1 字符计入长度
        if self._parts and self._length + len(sent) + 1 > self.target:
            self._carry_overlap(sent)
        if self._parts and self._length + len(sent) + 1 > self.hard_max:
            self.flush()  # 带着重叠也装不下：放弃重叠，从空块开始
        prefix = ""
        if self._parts:
            prefix = "\n" if starts_paragraph else _glue(self._parts[-1], sent)
        self._parts.append(prefix + sent)
        self._length += len(prefix) + len(sent)
        if not self._locators or self._locators[-1] != locator:
            self._locators.append(locator)

    def _carry_overlap(self, sent: str) -> None:
        """块满结清：把尾部完整句子带到新块开头；带过来还装不下就放弃重叠。"""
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
    """太短的块并进前一块（表格块不参与，硬上限不突破）。"""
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
    """前一块能不能吞下这块：两块都不是表格、这块够短、合并后不超硬上限。"""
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
    buf = [header]  # 每块都从表头开始，单独看也能看懂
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
    """分句；超长句再按次级边界切，保证没有切不动的句子。"""
    return [part for sent in split_sentences(text) for part in _split_long(sent, target)]


def _split_long(sent: str, target: int) -> list[str]:
    """超长句切块：窗口内找最靠后的分隔符下刀；实在没有就按长度硬切。"""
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
    """从尾部拿完整句子当重叠，总量不超 overlap；单句就超限则放弃。"""
    taken: list[str] = []
    total = 0
    for part in reversed(parts):
        if total + len(part) > overlap:
            break
        taken.insert(0, part)
        total += len(part)
        if total >= OVERLAP_MIN:  # 攒够了就收手，不贪多
            return taken
    return taken


def _join_parts(parts: list[str]) -> str:
    """把句子列表拼成块文本（拼接处按中英文决定要不要补空格）。"""
    out = ""
    for part in parts:
        out = part if not out else out + _glue(out, part) + part
    return out


def _glue(prev: str, nxt: str) -> str:
    """中英文拼接修正：前尾和后首都是 ASCII 字母/数字时补一个空格。"""
    if not prev or not nxt:
        return ""
    if _is_ascii_alnum(prev[-1]) and _is_ascii_alnum(nxt.lstrip()[0] if nxt.strip() else ""):
        return " "
    return ""


def _is_ascii_alnum(ch: str) -> bool:
    """是不是 ASCII 字母或数字。"""
    return ("a" <= ch <= "z") or ("A" <= ch <= "Z") or ("0" <= ch <= "9")
