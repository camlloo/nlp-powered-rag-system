"""规则重排。

对融合后的前 rerank_top_k 条执行：

- 标题路径命中查询词：每词 +TITLE_BONUS（封顶 TITLE_BONUS_CAP 词）；
- 显式实体（版本 / 型号编号 / 金额 / 百分比 / 日期）在正文精确出现：
  +ENTITY_BONUS（封顶 ENTITY_BONUS_CAP 处）；
- 用户明确给定版本时，仅提及"其他版本"且不含所问版本的块被过滤；
- 含相反条件的段落保持独立——本模块不做任何近重复删除。

奖励为加性常数（初始值，须在评测集上调优），不包装为概率或置信度。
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
    """按标题 / 实体命中给融合结果加奖励，返回按重排分降序的列表。"""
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
            continue  # 用户指定版本：过滤仅含其他版本的块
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
    """标题路径命中查询词：每词加一份奖励，封顶 TITLE_BONUS_CAP 词。"""
    matched = sum(1 for term in set(query_terms) if term and term in title_path)
    return TITLE_BONUS * min(matched, TITLE_BONUS_CAP)


def _entity_bonus(query_entities: list[tuple[str, str]], content: str) -> float:
    """显式实体在正文精确出现：每处加一份奖励，封顶 ENTITY_BONUS_CAP 处。"""
    lowered = content.lower()
    matched = sum(
        1 for etype, text in query_entities
        if etype in _MATCHABLE_TYPES and text.lower() in lowered
    )
    return ENTITY_BONUS * min(matched, ENTITY_BONUS_CAP)


def _mentions_only_other_versions(content: str, query_versions: set[str]) -> bool:
    chunk_versions = {e.text.lower() for e in extract_entities(content) if e.type == "version"}
    if not chunk_versions:
        return False  # 不含版本的块不过滤
    return not (chunk_versions & query_versions)
