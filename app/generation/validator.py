"""答案校验：检查模型交回来的答案在结构上站不站得住。

只查三件事，按顺序：答案不是空的；至少带了一个 [S1] 这样的引用；
所有被引用的编号都是本次真实给过模型的证据编号（防止编造 [S9]）。

不查事实对错——那靠评测和人工抽查。这里守住的是底线：
一个连来源都对不上的答案，根本不该出现在用户面前。
校验不过由调用方决定重生成一次（非流式）或标 notice（流式）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

CITATION_RE = re.compile(r"\[(S\d+)\]")


@dataclass
class ValidationResult:
    """校验结果：ok 为 False 时 error_code 说明哪条没过，invalid_sources 列出编造的编号。"""

    ok: bool
    error_code: str | None = None  # empty_answer | missing_citation | invalid_citation
    invalid_sources: list[str] = field(default_factory=list)


def validate_answer(answer: str | None, valid_source_ids: set[str]) -> ValidationResult:
    """结构校验三连：非空、有引用、引用编号全部真实存在。"""
    if not answer or not answer.strip():
        return ValidationResult(ok=False, error_code="empty_answer")
    cited = set(CITATION_RE.findall(answer))
    if not cited:
        return ValidationResult(ok=False, error_code="missing_citation")
    invalid = sorted(cited - set(valid_source_ids))
    if invalid:
        return ValidationResult(ok=False, error_code="invalid_citation", invalid_sources=invalid)
    return ValidationResult(ok=True)
