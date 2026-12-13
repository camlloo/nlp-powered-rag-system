"""文本型 PDF 解析：逐页抽文字，先打分再决定要不要这个文件。

PDF 抽出来的原始文字很脏：一行句话被硬切成好几行、目录页全是点线。
流程：逐页抽取 -> 折叠噪声（点线、连续空格）-> 按"可读比例 / 异常字符
比例 / 页面文字密度"打分 -> 不达标就标 needs_review（不进索引），
达标才继续往下切块。

软换行合并：PDF 的每行都是硬断的，要靠"上一行没以句末标点收尾"判断
哪两行其实是一句话，把断掉的句子接回去。
加密 PDF 和扫描件（抽不出文字层）都不在支持范围。
"""

from __future__ import annotations

import io
import re
import unicodedata

from pypdf import PdfReader

from app.core.config import Settings
from app.core.errors import NeedsReview
from app.nlp.cleaning import fold_pdf_noise
from app.parsers.base import ensure_page_count
from app.schemas.contracts import ParsedDocument, QualityReport, TextBlock

_BULLET_RE = re.compile(r"^\s*(?:[-*+•·]|\d+[.、)])\s+")


def parse_pdf(payload: bytes, title: str, settings: Settings) -> ParsedDocument:
    """主流程：抽取 -> 去噪 -> 打分，每页成一个文本块（定位记页码）。"""
    page_texts = _extract_pages(payload, settings)
    # 抽取噪声归一化（点线引导符 / 连续空白）：打分与切块使用同一份折叠后文本
    page_texts = [fold_pdf_noise(text) for text in page_texts]
    return ParsedDocument(
        fmt="pdf",
        title=title,
        blocks=[
            TextBlock(
                block_no=page_no + 1,
                kind="paragraph",
                text=_merge_soft_wraps(raw),
                locator={"type": "pdf", "page": page_no + 1, "block": 1},
            )
            for page_no, raw in enumerate(page_texts)
            if raw.strip()
        ],
        page_count=len(page_texts),
        quality=_score_pages(page_texts, settings),
    )


def _extract_pages(payload: bytes, settings: Settings) -> list[str]:
    """逐页抽取原始文本；损坏或加密的 PDF 转为可解释的 needs_review。"""
    try:
        reader = PdfReader(io.BytesIO(payload))
        if reader.is_encrypted:
            raise NeedsReview("PDF 已加密，不支持解析")
        ensure_page_count(len(reader.pages), settings)
        return [page.extract_text() or "" for page in reader.pages]
    except NeedsReview:
        raise
    except Exception as exc:  # noqa: BLE001
        raise NeedsReview(f"PDF 读取失败：{exc.__class__.__name__}") from exc


def _score_pages(page_texts: list[str], settings: Settings) -> QualityReport:
    """按三项指标打分：可读字符比例、异常字符比例、文字最少的页有多少字。"""
    total, readable, abnormal = _count_characters(page_texts)
    non_empty = [t for t in page_texts if t.strip()]
    min_page_chars = min((len(t.strip()) for t in non_empty), default=0)
    readable_ratio = readable / total if total else 0.0
    abnormal_ratio = abnormal / total if total else 1.0
    reasons = _quality_reasons(readable_ratio, abnormal_ratio, min_page_chars, settings)
    return QualityReport(
        readable_ratio=round(readable_ratio, 4),
        abnormal_char_ratio=round(abnormal_ratio, 4),
        min_page_chars=min_page_chars,
        needs_review=bool(reasons),
        reasons=reasons,
    )


def _count_characters(page_texts: list[str]) -> tuple[int, int, int]:
    """统计 (字符总数, 可读字符数, 异常字符数)；换行与制表符不计入。"""
    total = readable = abnormal = 0
    for text in page_texts:
        for ch in text:
            if ch in "\n\t":
                continue
            total += 1
            if _is_abnormal(ch):
                abnormal += 1
            elif not ch.isspace():
                readable += 1
    return total, readable, abnormal


def _quality_reasons(
    readable_ratio: float, abnormal_ratio: float, min_page_chars: int, settings: Settings
) -> list[str]:
    """把不达标项翻译成人话，作为 needs_review 的理由附在结果里。"""
    reasons: list[str] = []
    if readable_ratio < settings.pdf_min_readable_ratio:
        reasons.append(
            f"可读字符比例 {readable_ratio:.2f} 低于阈值 {settings.pdf_min_readable_ratio}"
        )
    if abnormal_ratio > settings.pdf_max_abnormal_ratio:
        reasons.append(
            f"异常字符比例 {abnormal_ratio:.2f} 高于阈值 {settings.pdf_max_abnormal_ratio}"
        )
    if min_page_chars < settings.pdf_min_page_chars:
        reasons.append(f"存在文本密度过低的页面（最少 {min_page_chars} 字符）")
    return reasons


def _is_abnormal(ch: str) -> bool:
    """异常字符：乱码占位符、私有区字符、控制字符（换行制表符除外）。"""
    if ch == "\ufffd":
        return True
    code = ord(ch)
    if 0xE000 <= code <= 0xF8FF:  # 私有区
        return True
    return unicodedata.category(ch) == "Cc" and ch not in "\n\t"


def _merge_soft_wraps(raw: str) -> str:
    """软换行合并：与上一行是软换行关系则拼接，否则另起一行。"""
    merged: list[str] = []
    for line in raw.splitlines():
        line = line.rstrip()
        if not line.strip():
            continue
        if merged and _is_soft_wrap(merged[-1], line):
            merged[-1] = _join_lines(merged[-1], line)
        else:
            merged.append(line)
    return "\n".join(merged)


def _is_soft_wrap(prev: str, line: str) -> bool:
    """上一行没以句末标点 / 冒号收尾，且当前行不是列表项，就算软换行。"""
    if _BULLET_RE.match(line):
        return False
    return not prev.rstrip().endswith(("。", "！", "？", "；", "：", "!", "?", ";", ":"))


def _join_lines(prev: str, line: str) -> str:
    """拼接规则：断词（小写接续）去连字符；型号编号保留连字符；中文之间不加空格。"""
    stripped_next = line.lstrip()
    if prev.endswith("-") and stripped_next:
        first = stripped_next[0]
        if first.islower():
            return prev[:-1] + stripped_next  # 断词延续
        if first.isdigit() or first.isupper():
            return prev + stripped_next  # 型号 / 编号
    if _is_cjk(prev[-1]) or _is_cjk(stripped_next[0]):
        return prev + line
    return f"{prev} {line}"


def _is_cjk(ch: str) -> bool:
    """是不是中文字符（含中文标点），决定拼接时要不要补空格。"""
    return "\u4e00" <= ch <= "\u9fff" or "\u3000" <= ch <= "\u303f" or ch in "，。！？；：、（）”"
