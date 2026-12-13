"""规则重排：融合之后，再按"标题对得上、实体对得上"微调一次排名。

对融合后的前 rerank_top_k 条：

- 查询词出现在块的标题路径里，每词加 TITLE_BONUS，最多加 3 个词；
- 查询里的版本号、金额、日期这类实体在正文里原样出现，每处加
  ENTITY_BONUS，最多加 2 处；
- 用户明确问了某版本（比如 v2.1.3）时，块里只提别的版本的直接过滤掉；
- 不做任何去重：两段内容像就让它俩都留着，防止相反条件的段落被误删。

奖励就是加性常数（初始值，靠评测调优），不是概率也不是置信度。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.nlp.entities import extract_entities

TITLE_BONUS = 0.05
TITLE_BONUS_CAP = 3
ENTITY_BONUS = 0.05
ENTITY_BONUS_CAP = 2

# 参与正文匹配奖励的实体类型
_MATCHABLE_TYPES = {"version", "id", "money", "percent", "date"}
_VERSION_TYPES = {"version"}


@dataclass
class RerankedItem:
    """一个块的重排结果：融合分打底，加上标题/实体奖励。"""

    chunk_id: int
    fused_score: float
    rerank_score: float
    title_bonus: float
    entity_bonus: float


def rerank(
    query_terms: list[str],
    query_entities: list[tuple[str, str]],
    fused: list[tuple[int, float]],
    records: dict[int, object],  # chunk_id -> ChunkRecord
    *,
    top_k: int = 30,
) -> list[RerankedItem]:
    """给融合结果加奖励分，返回按重排分降序的列表（同分按块 ID）。"""
    candidates = fused[: max(0, top_k)]
    query_versions = {
        text.lower() for etype, text in query_entities if etype in _VERSION_TYPES
    }
    results: list[RerankedItem] = []
    for chunk_id, fused_score in candidates:
        record = records.get(chunk_id)
        if record is None:
            continue
        if query_versions and _mentions_only_other_versions(record.content, query_versions):
            continue  # 用户指定了版本：只讲别的版本的块不要
        title_bonus = _title_bonus(query_terms, record.title_path)
        entity_bonus = _entity_bonus(query_entities, record.content)
        results.append(
            RerankedItem(
                chunk_id=chunk_id,
                fused_score=fused_score,
                rerank_score=fused_score + title_bonus + entity_bonus,
                title_bonus=title_bonus,
                entity_bonus=entity_bonus,
            )
        )
    results.sort(key=lambda item: (-item.rerank_score, item.chunk_id))
    return results


def _title_bonus(query_terms: list[str], title_path: str) -> float:
    """标题路径命中查询词：每词一份奖励，封顶 TITLE_BONUS_CAP 词。"""
    matched = sum(1 for term in set(query_terms) if term and term in title_path)
    return TITLE_BONUS * min(matched, TITLE_BONUS_CAP)


def _entity_bonus(query_entities: list[tuple[str, str]], content: str) -> float:
    """查询实体在正文原样出现：每处一份奖励，封顶 ENTITY_BONUS_CAP 处。"""
    lowered = content.lower()
    matched = sum(
        1 for etype, text in query_entities
        if etype in _MATCHABLE_TYPES and text.lower() in lowered
    )
    return ENTITY_BONUS * min(matched, ENTITY_BONUS_CAP)


def _mentions_only_other_versions(content: str, query_versions: set[str]) -> bool:
    """块里提到的版本全是"别的版本"才算命中；压根没提版本的不受影响。"""
    chunk_versions = {e.text.lower() for e in extract_entities(content) if e.type == "version"}
    if not chunk_versions:
        return False
    return not (chunk_versions & query_versions)
