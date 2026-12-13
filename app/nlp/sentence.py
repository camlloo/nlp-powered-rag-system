"""规则分句：把一段话切成一条条完整的句子。

按"。！？；!?;."这些句末符号切，但直接切会切坏很多东西：网址里的点、
IP 地址、小数和版本号（30.5、v2.1.3）、"e.g.""No."这类缩写。办法是
先用占位符把"不能切的地方"盖住，切完再原样还原。

还有一个细节：句末标点出现在没闭合的引号里不算句子结束——
他说："你好。"其实话还没说完，不能在那里下刀。
"""

from __future__ import annotations

import re

SENT_PUNCT = "。！？；!?;."

# 保护模式：命中部分用占位符替换，切分后还原
_PROTECT_RES = [
    re.compile(r"https?://[^\s，。；！？、]+", re.IGNORECASE),
    re.compile(r"\d{1,3}(?:\.\d{1,3}){3}"),  # IPv4
    re.compile(r"\d+(?:\.\d+)+"),  # 小数与版本号 30.5 / 2.1.3
    re.compile(r"(?:[eE]\.[gG]\.|[iI]\.[eE]\.|etc\.|vs\.|No\.|Mr\.|Dr\.)"),
    re.compile(r"[A-Za-z]{1,10}-\d+(?:[A-Za-z-]*\d)*"),  # 型号 XY-100
    re.compile(r"[¥￥]\s*\d[\d,，]*(?:\.\d+)?"),  # 金额符号前缀
]

_PLACEHOLDER = "\x00{}\x01"
_PLACEHOLDER_RE = re.compile("\x00(\\d+)\x01")

# 成对引号：句末边界只在引号闭合后确认
_QUOTE_PAIRS = {"“": "”", "«": "»", "「": "」", "『": "』", '"': '"', "'": "'"}


def split_sentences(text: str) -> list[str]:
    """分句并保留句尾符号；被保护的模式原样还原，切出来的空句子丢掉。"""
    if not text or not text.strip():
        return []

    protected: list[str] = []

    def _protect(match: re.Match[str]) -> str:
        protected.append(match.group(0))
        return _PLACEHOLDER.format(len(protected) - 1)

    masked = text
    for pattern in _PROTECT_RES:
        masked = pattern.sub(_protect, masked)

    sentences: list[str] = []
    buffer: list[str] = []
    quote_stack: list[str] = []
    for ch in masked:
        buffer.append(ch)
        if quote_stack and ch == quote_stack[-1]:
            quote_stack.pop()  # 引号闭合了
        elif ch in _QUOTE_PAIRS:
            quote_stack.append(ch)  # 开了个新引号
        if ch in SENT_PUNCT and not quote_stack:
            # 引号全部闭合时的句末符号才是真句子边界
            sentences.append("".join(buffer))
            buffer = []
    tail = "".join(buffer)
    if tail:
        if tail.strip() or not sentences:
            sentences.append(tail)
        else:
            sentences[-1] += tail  # 仅剩空白时并入上一句，保留原样

    restored = []
    for sent in sentences:
        sent = _PLACEHOLDER_RE.sub(lambda m: protected[int(m.group(1))], sent)
        if sent.strip():
            restored.append(sent)
    return restored
