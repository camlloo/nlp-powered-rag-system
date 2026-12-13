"""证据选择：从重排结果里挑出"又相关又不重复"的几块，并决定要不要拒答。

两件事：

- MMR 选块（select_evidence）：一味挑最高分会选出一堆内容重复的块。
  MMR 打分 = λ × 相关度 − (1−λ) × 与已选块的最大相似度，即"既要贴题，
  又别和已经选中的重复"。λ=0.75 偏重相关；相似度直接用归一化向量的内积。
  目标 4~6 块，但剩下的候选 MMR 得分不为正就停手——宁缺毋滥，
  不为凑数塞进无关的块。
- 拒答门槛（evaluate_gate）：保守策略，只有两种情况拒答——两路召回一个
  块都没有，或者最高余弦低于下限且查询词一个都没盖住。阈值是占位值，
  等评测集校准；宁可少答，不让模型拿三块不相关的资料硬编。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class EvidenceGate:
    """证据门的判定结果：放行还是拒答，附上指标供调试页展示。"""

    status: str  # "ok" | "insufficient_evidence"
    metrics: dict = field(default_factory=dict)


def select_evidence(
    reranked: list[tuple[int, float]],
    matrix: np.ndarray,
    chunk_ids: list[int],
    *,
    max_blocks: int = 6,
    mmr_lambda: float = 0.75,
) -> list[int]:
    """从重排结果里选证据块，返回按入选顺序排列的块 ID 列表。"""
    if not reranked or max_blocks <= 0:
        return []
    row_of = {cid: pos for pos, cid in enumerate(chunk_ids)}
    top_score = reranked[0][1]
    remaining = list(reranked)
    selected_rows: list[int] = []
    selected: list[int] = []

    while remaining and len(selected) < max_blocks:
        # 每轮对所有剩余候选算一次 MMR 分，挑最高的那块入选
        best_item = None
        best_score = -float("inf")
        for chunk_id, score in remaining:
            row = row_of.get(chunk_id)
            if row is None:
                continue
            # 相关度按重排分占比算（第一名 = 1.0），消除分数绝对值的影响
            rel = (score / top_score) if top_score > 0 else 0.0
            if selected_rows:
                sim = float(np.max(matrix[selected_rows] @ matrix[row]))
            else:
                sim = 0.0  # 还没选任何块时，没有"重复"可言
            mmr = mmr_lambda * rel - (1 - mmr_lambda) * sim
            if mmr > best_score:
                best_item, best_score = (chunk_id, row), mmr
        if best_item is None:
            break
        if selected and best_score <= 0:
            break  # 剩下的候选全是冗余或不相关：宁缺毋滥，就此收手
        chunk_id, row = best_item
        selected.append(chunk_id)
        selected_rows.append(row)
        remaining = [(cid, s) for cid, s in remaining if cid != chunk_id]
    return selected


def evaluate_gate(
    *,
    has_candidates: bool,
    top_cosine: float | None,
    keyword_coverage: float,
    cosine_floor: float,
) -> EvidenceGate:
    """拒答判定：没候选必拒；最高余弦低于下限且查询词零覆盖也拒。"""
    metrics = {
        "has_candidates": has_candidates,
        "top_cosine": top_cosine,
        "keyword_coverage": round(keyword_coverage, 4),
        "cosine_floor": cosine_floor,
    }
    if not has_candidates:
        return EvidenceGate(status="insufficient_evidence", metrics=metrics)
    if top_cosine is not None and top_cosine < cosine_floor and keyword_coverage == 0:
        return EvidenceGate(status="insufficient_evidence", metrics=metrics)
    return EvidenceGate(status="ok", metrics=metrics)


def keyword_coverage(query_terms: list[str], evidence_texts: list[str]) -> float:
    """查询词项有多少比例出现在证据文本里（0~1），一个都没出现就是 0。"""
    if not query_terms:
        return 0.0
    haystack = "\n".join(evidence_texts)
    matched = sum(1 for term in set(query_terms) if term in haystack)
    return matched / len(set(query_terms))
