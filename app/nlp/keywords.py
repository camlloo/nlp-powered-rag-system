"""关键词抽取：对每块已分好的词算 TF-IDF，取权重最高的当关键词。

TF-IDF 的直觉：TF（词在这块里出现得多不多）乘 IDF（这词在整库里稀不
稀有），乘出来就是"既在这块重要、又不烂大街"的分数。同分按词的
字典序排，保证每次结果一样。不用 jieba.analyse——它内部重新开 HMM，
破坏确定性。
"""

from __future__ import annotations

import math
from collections import Counter

MAX_KEYWORDS = 8


def corpus_idf(tokens_lists: list[list[str]]) -> dict[str, float]:
    """从当前文档集合统计 IDF：越稀有的词值越高（与 BM25 同一口径）。"""
    n_docs = len(tokens_lists)
    df: Counter[str] = Counter()
    for tokens in tokens_lists:
        df.update(set(tokens))
    return {
        term: math.log(1 + (n_docs - freq + 0.5) / (freq + 0.5))
        for term, freq in df.items()
    }


def extract_keywords(tokens_lists: list[list[str]]) -> list[list[str]]:
    """批量抽关键词：全库 IDF 只算一次，再逐块取 top。"""
    idf = corpus_idf(tokens_lists)
    return [top_keywords(tokens, idf) for tokens in tokens_lists]


def top_keywords(tokens: list[str], idf: dict[str, float]) -> list[str]:
    """单块的 top 关键词：分数降序，同分按字典序，最多 MAX_KEYWORDS 个。"""
    if not tokens:
        return []
    tf = Counter(tokens)
    total = len(tokens)
    scored = [
        (count / total * idf.get(term, math.log(1 + 0.5)), term)
        for term, count in tf.items()
    ]
    # 确定性排序：分数降序，同分按词项字典序
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return [term for _, term in scored[:MAX_KEYWORDS]]
