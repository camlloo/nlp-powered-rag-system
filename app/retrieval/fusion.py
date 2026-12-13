"""向量召回与 RRF 融合：两条找块的路子，最后合成一份排名。

- dense_topk 是向量路：问题和块都变成了向量，方向越接近就越像。
  矩阵和查询向量都已归一化，点积就是余弦相似度，直接全库排一遍取前 k。
- rrf_merge 是合排名：BM25 和向量各出一份排名，合成时只看名次不看分数
  （两边的分数单位完全不同，不能直接加）。每份排名里第 rank 名得
  1/(60+rank) 分，同一个块在两份排名里都靠前，总分就高。
"""

from __future__ import annotations

import numpy as np

RRF_CONSTANT = 60


def dense_topk(
    matrix: np.ndarray,
    chunk_ids: list[int],
    query_vector: np.ndarray,
    k: int = 50,
    allowed_ids: set[int] | None = None,
) -> list[tuple[int, float]]:
    """全库精确向量召回前 k；allowed_ids 里的块才参与，其余分数压成负无穷。"""
    if matrix.shape[0] != len(chunk_ids):
        raise ValueError("chunk alignment mismatch")
    if matrix.ndim != 2 or matrix.shape[1] != query_vector.size:
        raise ValueError("vector space mismatch")
    if k <= 0 or not chunk_ids:
        return []
    scores = matrix @ query_vector
    if allowed_ids is not None:
        # 没权限的块分数置为负无穷：名次必然垫底，等于不参与
        allowed = np.array([cid in allowed_ids for cid in chunk_ids])
        scores = np.where(allowed, scores, np.float32(-np.inf))
    # 同分时按块 ID 排序，保证结果可复现
    order = sorted(range(len(chunk_ids)), key=lambda i: (-float(scores[i]), chunk_ids[i]))
    return [(chunk_ids[i], float(scores[i])) for i in order[:k]]


def rrf_merge(
    ranked_lists: list[list[int]],
    weights: list[float] | None = None,
    constant: int = RRF_CONSTANT,
) -> list[tuple[int, float]]:
    """把多份排名合成一份，输出按 (-分值, 块 ID) 排序，严格确定。

    ranked_lists 是若干份块 ID 排名（第 1 名、第 2 名……）；
    weights 用来给不同通道配权重（默认各通道一视同仁）。
    """
    weights = weights if weights is not None else [1.0] * len(ranked_lists)
    if len(weights) != len(ranked_lists):
        raise ValueError("weight count mismatch")
    scores: dict[int, float] = {}
    for ids, weight in zip(ranked_lists, weights, strict=True):
        seen: set[int] = set()
        for rank, chunk_id in enumerate(ids, start=1):
            if chunk_id in seen:
                raise ValueError("duplicate chunk in ranking")
            seen.add(chunk_id)
            # 名次越好分越高；+60 让头部名次之间的差距不那么悬殊
            scores[chunk_id] = scores.get(chunk_id, 0.0) + (weight / (constant + rank))
    return sorted(scores.items(), key=lambda x: (-x[1], x[0]))
