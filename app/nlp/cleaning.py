"""文本清洗：一份内容两种口径——给人看的和给检索用的。

- 展示文本（content）：只删零宽字符和控制字符，标点、换行、编号、
  数值都保留——这是用户在引用详情里看到的"原文"；
- 检索文本（search_text）：洗得更狠，全半角统一、空白压缩、英文统一
  小写，但金额、单位、日期、否定词这些改变语义的东西必须保住——
  "不能吃"被洗成"能吃"，检索语义就完全反了。

页眉页脚剔除：至少 3 页的文档里，同一个位置（首行/末行）出现相同短行
的页面超过六成，基本就是页眉页脚，整篇统一删掉。
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter

from app.schemas.contracts import ParsedDocument, TextBlock

_SPACE_RE = re.compile(r"[ \t\f\v]+")
_BLANK_RE = re.compile(r"\n{3,}")

# 点线引导符：一个或多个「空白+句点」组合（目录页 " .  .  . " 等）。
# 句点前无空白则不匹配，因此省略号 "..." 与编号 "1." "1.2.3" 不受影响。
_DOT_LEADER_RE = re.compile(r"(?:[ \t]+\.)+[ \t]*")

# 页眉页脚判定：短行（≤40 字符）、去空白后比较，在至少 60% 的页面上重复
_HEADER_LINE_MAX = 40
_HEADER_RATIO = 0.6


def fold_pdf_noise(text: str) -> str:
    """折叠 PDF 抽取噪声：目录页的" . . . "点线和连续空格压成单个空格。

    点线里的空格会拉低可读字符比例，把好文档误判成 needs_review；
    残留的点号还会混进检索词污染匹配。换行结构保留。
    """
    t = _DOT_LEADER_RE.sub(" ", text)
    return _SPACE_RE.sub(" ", t)


def normalize_search_text(text: str) -> str:
    """检索文本归一化：查询侧和文档侧用同一个函数，两边词项口径才对得上。"""
    t = unicodedata.normalize("NFKC", text)
    t = t.replace("\ufeff", "").replace("\u200b", "").replace("\u3000", " ")
    t = _SPACE_RE.sub(" ", t)
    t = re.sub(r" ?\n ?", "\n", t)
    t = _BLANK_RE.sub("\n\n", t)
    # 英文统一小写：只动 ASCII 字母，数字和中文不受影响
    t = "".join(ch.lower() if "a" <= ch <= "z" else ch for ch in t)
    return t.strip()


def clean_display_text(text: str) -> str:
    """展示文本清洗：只删零宽与控制字符，其余原样保留。"""
    kept = []
    for ch in text:
        if ch in ("\n", "\t"):
            kept.append(ch)
        elif unicodedata.category(ch) not in ("Cc", "Cf"):
            kept.append(ch)
    return "".join(kept).strip()


def remove_repeated_page_lines(parsed: ParsedDocument) -> list[str]:
    """剔除跨页页眉页脚，返回被删的行（写进处理日志）。

    只对 PDF 生效；正文里偶尔重复的句子不受影响——只有"位置相同
    （首行/末行）+ 短行 + 大半数页面都出现"三个条件同时满足才删。
    """
    if parsed.fmt != "pdf" or len(parsed.blocks) < 3:
        return []
    candidates = _repeated_edge_lines(parsed.blocks)
    if not candidates:
        return []
    return _strip_edge_lines(parsed.blocks, candidates)


def _repeated_edge_lines(blocks: list[TextBlock]) -> set[tuple[str, str]]:
    """统计各页首行/末行，找出重复超过六成的短行，返回 (位置, 归一化文本)。"""
    page_count = len(blocks)
    counts: dict[str, Counter[str]] = {"first": Counter(), "last": Counter()}
    for block in blocks:
        lines = [ln.strip() for ln in block.text.splitlines() if ln.strip()]
        if not lines:
            continue
        for position, line in (("first", lines[0]), ("last", lines[-1])):
            if len(line) <= _HEADER_LINE_MAX:
                counts[position][_normalize_line(line)] += 1
    return {
        (position, key)
        for position, counter in counts.items()
        for key, count in counter.items()
        if count / page_count >= _HEADER_RATIO
    }


def _strip_edge_lines(blocks: list[TextBlock], candidates: set[tuple[str, str]]) -> list[str]:
    """按候选位置删页眉页脚（原位改写块文本），返回被移除的行。"""
    removed: list[str] = []
    for block in blocks:
        lines = [ln for ln in block.text.splitlines() if ln.strip()]
        if not lines:
            continue
        kept: list[str] = []
        for idx, line in enumerate(lines):
            position = "first" if idx == 0 else "last" if idx == len(lines) - 1 else ""
            if position and (position, _normalize_line(line)) in candidates:
                removed.append(line.strip())
            else:
                kept.append(line)
        block.text = "\n".join(kept)
    return removed


def _normalize_line(line: str) -> str:
    """行归一化：去空格、小写、统一全半角，用来比较两行是不是同一句。"""
    return unicodedata.normalize("NFKC", line).replace(" ", "").lower()
