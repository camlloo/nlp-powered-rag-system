"""规则实体抽取：用正则把硬信息抓出来——日期、金额、百分比、版本号等。

抽出来的实体有两个用途：

- 重排加权：查询里的版本号在块正文里原样出现，这块就加分（retrieval）；
- 近重复保护：两段文字九成像，但金额或日期不同，就不能当成重复丢掉
  （dedup 的"受保护差异"就是靠实体签名判的）。

纯规则零模型：快、结果确定，缺点是覆盖面有限——够本项目用。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from app.nlp.tokenizer import load_stopwords

_ENTITY_RES: dict[str, list[re.Pattern[str]]] = {
    "date": [
        re.compile(r"\d{4}年\d{1,2}月\d{1,2}日"),
        re.compile(r"\d{4}-\d{1,2}-\d{1,2}"),
        re.compile(r"\d{1,2}月\d{1,2}日"),
        re.compile(r"\d+\s*(?:个?月|日|天|年|小时|分钟|周)"),
    ],
    "money": [
        re.compile(r"[¥￥]\s*\d[\d,，]*(?:\.\d+)?"),
        re.compile(r"\d[\d,，]*(?:\.\d+)?\s*(?:元|万元|人民币|美元)"),
    ],
    "percent": [re.compile(r"\d+(?:\.\d+)?\s*[%％]")],
    "version": [
        re.compile(r"[vV]\d+(?:\.\d+)+"),
        re.compile(r"\b\d+(?:\.\d+){2,}\b"),
    ],
    "id": [re.compile(r"\b[A-Za-z]{1,10}-\d+(?:[A-Za-z-]*\d)*\b")],
    "ip": [re.compile(r"\d{1,3}(?:\.\d{1,3}){3}")],
    "url": [re.compile(r"https?://\S+", re.IGNORECASE)],
}


@dataclass(frozen=True)
class Entity:
    """一个实体：类型、原文、起止位置。"""

    type: str
    text: str
    start: int
    end: int


def extract_entities(text: str) -> list[Entity]:
    """跑全部正则抓实体，按出现位置排序（同一位置的长的优先）。"""
    found: list[Entity] = []
    for etype, patterns in _ENTITY_RES.items():
        for pattern in patterns:
            for match in pattern.finditer(text):
                found.append(Entity(etype, match.group(0), match.start(), match.end()))
    return sorted(found, key=lambda e: (e.start, -e.end))


def dictionary_entities(text: str) -> list[Entity]:
    """业务词典实体：词典词条（产品名、术语）在文本中的每次出现。"""
    stopwords = load_stopwords()
    found: list[Entity] = []
    lowered = text.lower()
    for term in _dictionary_terms():
        if term in stopwords or len(term) < 2:
            continue
        start = 0
        while (idx := lowered.find(term, start)) != -1:
            found.append(Entity("dict", term, idx, idx + len(term)))
            start = idx + len(term)
    return found


@lru_cache(maxsize=1)
def _dictionary_terms() -> tuple[str, ...]:
    """加载业务词典词条（小写）；只读一次，之后直接用缓存。"""
    from app.nlp.tokenizer import DICT_DIR

    terms: list[str] = []
    if DICT_DIR.is_dir():
        for path in sorted(DICT_DIR.glob("*.dict")):
            for line in path.read_text(encoding="utf-8").splitlines():
                word = line.split()[0].strip() if line.strip() else ""
                if word and not word.startswith("#"):
                    terms.append(word.lower())
    return tuple(terms)


def entity_signature(text: str) -> frozenset[tuple[str, str]]:
    """实体签名：两段文本签名不同 = 金额/日期等变了，不能当重复处理。"""
    return frozenset((e.type, e.text) for e in extract_entities(text))
