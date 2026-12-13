"""去重与近重复：完全一样的块直接丢，长得像的块只标记、不删除。

- 完全重复：规范化文本的 SHA-256 相同，后面的直接剔除（流水线里做）；
- 近重复：字符 5-gram 的 Jaccard 相似度超过阈值算候选。但候选不会自动删：
  两段话九成像，剩下的一成可能是"金额不同"或"多了一个'不'字"——
  这些是受保护差异，必须当两个独立来源保留，交给人工或评测去判断。
"""

from __future__ import annotations

import hashlib

from app.nlp.entities import entity_signature

NGRAM_SIZE = 5
NEAR_DUP_THRESHOLD = 0.9

# 否定/条件标记：出现次数不同即视为受保护差异
_NEGATION_WORDS = (
    "不", "未", "无", "禁止", "不得", "不应", "不能",
    "除外", "除非", "至少", "最多", "低于", "超过", "以上", "以下",
)


def text_sha256(text: str) -> bytes:
    """块级规范化文本哈希，和库里 input_sha256 同一口径（BYTEA）。"""
    return hashlib.sha256(text.encode("utf-8")).digest()


def char_ngrams(text: str, n: int = NGRAM_SIZE) -> set[str]:
    """字符 5-gram 集合：文本滑窗切段，用来算相似度；太短的整段当一个。"""
    compact = "".join(text.split())
    if len(compact) < n:
        return {compact} if compact else set()
    return {compact[i : i + n] for i in range(len(compact) - n + 1)}


def jaccard(a: set[str], b: set[str]) -> float:
    """两个集合的交并比：交集越大越像，任一为空算 0。"""
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def is_protected_difference(text_a: str, text_b: str) -> bool:
    """受保护差异：实体签名不同（金额/日期变了）或否定词数量不同。"""
    if entity_signature(text_a) != entity_signature(text_b):
        return True
    for word in _NEGATION_WORDS:
        if text_a.count(word) != text_b.count(word):
            return True
    return False


def near_duplicate_pairs(
    items: list[tuple[int, str]], threshold: float = NEAR_DUP_THRESHOLD
) -> list[tuple[int, int]]:
    """两两算相似度挑近重复候选（O(n²)，文档内块数量级可接受）。

    返回 (i, j) 索引对；受保护差异的候选不输出——它们看着像，
    语义不同，必须都保留。
    """
    ngrams = {idx: char_ngrams(text) for idx, text in items}
    texts = dict(items)
    pairs: list[tuple[int, int]] = []
    ordered = [idx for idx, _ in items]
    for pos, i in enumerate(ordered):
        for j in ordered[pos + 1 :]:
            if jaccard(ngrams[i], ngrams[j]) >= threshold:
                if is_protected_difference(texts[i], texts[j]):
                    continue
                pairs.append((i, j))
    return sorted(pairs)
