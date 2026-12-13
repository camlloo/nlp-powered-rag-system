"""BM25 词项召回：靠"关键词对得上"找块。

建索引时把每个块的词项记进倒排表（词 -> 出现在哪些块）；
提问时切出查询词，逐个查表，命中的块按 BM25 打分排序。
分高 = 查询词在这块里出现得多，而且这个词不是烂大街的常见词
（越稀有的词越"值钱"，这就是 IDF 的作用）。
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field


@dataclass
class BM25Index:
    """一份快照的 BM25 倒排索引，挂在 LoadedIndex.derived 上随快照换入换出。"""

    chunk_ids: list[int] = field(default_factory=list)
    idf: dict[str, float] = field(default_factory=dict)
    # term -> [(doc_pos, tf)]：这个词出现在第几个块、出现次数
    postings: dict[str, list[tuple[int, float]]] = field(default_factory=dict)
    doc_len: list[int] = field(default_factory=list)  # 每个块有多少个词
    avgdl: float = 0.0  # 全库平均块长
    k1: float = 1.5
    b: float = 0.75

    @classmethod
    def build(
        cls,
        chunk_ids: list[int],
        token_lists: list[list[str]],
        *,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> BM25Index:
        """从一份"块 ID + 每块的词项列表"建倒排表。"""
        if len(chunk_ids) != len(token_lists):
            raise ValueError("chunk/token count mismatch")
        n = len(chunk_ids)
        df: Counter[str] = Counter()  # 有多少个块包含这个词
        postings: dict[str, list[tuple[int, float]]] = defaultdict(list)
        doc_len: list[int] = []
        for pos, tokens in enumerate(token_lists):
            doc_len.append(len(tokens))
            for term, tf in Counter(tokens).items():
                df[term] += 1
                postings[term].append((pos, float(tf)))
        # IDF：越稀有的词值越高；加 1 取对数做平滑，避免出现负数
        idf = {
            term: math.log(1 + (n - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }
        avgdl = (sum(doc_len) / n) if n else 0.0
        return cls(
            chunk_ids=list(chunk_ids),
            idf=dict(idf),
            postings=dict(postings),
            doc_len=doc_len,
            avgdl=avgdl,
            k1=k1,
            b=b,
        )

    def search(
        self,
        query_terms: list[str],
        k: int = 50,
        allowed_ids: set[int] | None = None,
    ) -> list[tuple[int, float]]:
        """用查询词查倒排表打分，返回前 k 个 (块 ID, 分数)。

        allowed_ids 是可见性过滤后的白名单：不在名单里的块直接跳过，
        连分都不打，保证没权限的内容连排序机会都没有。
        """
        if k <= 0 or not self.chunk_ids or not query_terms:
            return []
        scores: defaultdict[int, float] = defaultdict(float)
        for term in set(query_terms):
            idf = self.idf.get(term)
            if idf is None:
                continue  # 词库里没有这个词，跳过
            for pos, tf in self.postings[term]:
                chunk_id = self.chunk_ids[pos]
                if allowed_ids is not None and chunk_id not in allowed_ids:
                    continue
                # 块越长，单个词的权重越稀释（b 控制稀释力度）
                dl_ratio = self.doc_len[pos] / self.avgdl if self.avgdl > 0 else 0.0
                denom = tf + self.k1 * (1 - self.b + self.b * dl_ratio)
                scores[pos] += idf * tf * (self.k1 + 1) / denom
        # 同分时按块 ID 排序，保证每次跑出来的顺序都一样
        order = sorted(scores.items(), key=lambda x: (-x[1], self.chunk_ids[x[0]]))
        return [(self.chunk_ids[pos], score) for pos, score in order[:k]]
