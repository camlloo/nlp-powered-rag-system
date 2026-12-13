"""查询预处理：把用户的原话收拾成检索好用的样子。

一次提问进来先过四道工序：

1. 归一化 + 分词：和文档侧用同一套清洗、同一个分词器，保证口径一致；
2. 同义词扩展：内置几组固定同义词（时限/期限、账号/账户、额度/限额），
   问到其中任一个就把其余的补进检索词——只做有限扩展，不乱合并概念；
3. 实体抽取：版本号、金额、日期这些硬信息抽出来，供重排加权用；
4. 指代消解：问题里出现"它""上述规定"这类词时，从上一轮回答里找唯一
   实体补全；找不到或有歧义就明确要求用户澄清，绝不瞎猜改写。

历史对话只用来消指代，不当作新证据——检索永远只面向当前快照。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.nlp.cleaning import normalize_search_text
from app.nlp.entities import extract_entities
from app.nlp.tokenizer import content_terms

# 受控同义词组（词元粒度；组内任一词出现则补全其余词）
SYNONYM_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({"时限", "期限"}),
    frozenset({"账号", "账户"}),
    frozenset({"额度", "限额"}),
)

# 明确指代词：命中才尝试追问补全
COREFERENCE_MARKERS = ("它", "其", "该产品", "该制度", "该文件", "上述规定", "此产品")


@dataclass
class QueryPlan:
    """一次提问的完整检索计划：原文、向量口径文本、检索词、实体。"""

    original: str
    normalized: str  # 轻量规范化文本（向量输入口径）
    terms: list[str]  # 词项通道输入（含同义词扩展）
    entities: list[tuple[str, str]] = field(default_factory=list)  # (类型, 文本)
    clarification_required: bool = False


@dataclass(frozen=True)
class FollowUp:
    """追问补全的结果：补上唯一实体，或因歧义需要用户澄清；都没有则不处理。"""

    entity: str | None = None
    ambiguous: bool = False


def preprocess(question: str, history: list[dict] | None = None) -> QueryPlan:
    """把一句原话处理成 QueryPlan；需要澄清时直接标记，不再往下走。"""
    question = question.strip()
    normalized = normalize_search_text(question)
    entities = [(e.type, e.text) for e in extract_entities(question)]
    entities.extend(_dictionary_entities(normalized))

    follow_up = _resolve_follow_up(question, history)
    plan = QueryPlan(
        original=question,
        normalized=normalized,
        terms=_expand_synonyms(content_terms(normalized)),
        entities=entities,
        clarification_required=follow_up.ambiguous,
    )
    if follow_up.entity:
        # 补上指代实体后重新分词和扩展同义词，两条通道口径保持一致
        plan.normalized = normalize_search_text(f"{normalized} {follow_up.entity}")
        plan.terms = _expand_synonyms(content_terms(plan.normalized))
        plan.entities.append(("coref", follow_up.entity))
    return plan


def _expand_synonyms(terms: list[str]) -> list[str]:
    """组内任一词出现就补全其余同义词；原顺序在前、扩展词在后，确定性输出。"""
    term_set = set(terms)
    for group in SYNONYM_GROUPS:
        if term_set & group:
            term_set |= group
    seen: set[str] = set()
    ordered: list[str] = []
    for term in terms + sorted(term_set - set(terms)):
        if term not in seen:
            seen.add(term)
            ordered.append(term)
    return ordered


def _dictionary_entities(text: str) -> list[tuple[str, str]]:
    """业务词典实体：词典词条（如产品名）在文本里的出现。"""
    from app.nlp.entities import dictionary_entities

    return [(e.type, e.text) for e in dictionary_entities(text)]


def _resolve_follow_up(question: str, history: list[dict] | None) -> FollowUp:
    """问题里出现指代词时，从上一轮回答里找唯一实体补全。

    找不到实体或找到多个都算歧义：让用户澄清，绝不替用户猜。
    """
    if not any(marker in question for marker in COREFERENCE_MARKERS):
        return FollowUp()
    if not history:
        return FollowUp(ambiguous=True)
    last = history[-1].get("content", "")
    unique: dict[str, None] = {}
    for entity in extract_entities(last):
        unique.setdefault(entity.text, None)
    for _, text in _dictionary_entities(last):
        unique.setdefault(text, None)
    if len(unique) == 1:
        return FollowUp(entity=next(iter(unique)))
    return FollowUp(ambiguous=True)  # 零个或多个实体：歧义，需澄清
