"""分词与词项：jieba 精确模式 + 业务词典，全程关闭 HMM。

- 业务词典在 resources/dictionaries/（产品名、术语等），启动时加载进
  jieba，保证专有名词不被切碎；
- 停用词在 resources/stopwords/，但"不、未、禁止、至少、最多"这类
  否定和条件词受保护：就算出现在停用词表里也必须保留——"不能吃什么"
  滤掉"不"字，检索就变成"能吃什么"，语义完全反了；
- 用精确模式（HMM 关闭）保证同一段文本分出来的词永远一样；
  不用 jieba.analyse——它会重新开 HMM，破坏确定性。
"""

from __future__ import annotations

import hashlib
import unicodedata
from functools import lru_cache
from pathlib import Path

import jieba

RESOURCES_DIR = Path("resources")
DICT_DIR = RESOURCES_DIR / "dictionaries"
STOPWORDS_DIR = RESOURCES_DIR / "stopwords"

# 受保护的否定/条件词：即使出现在停用词文件中也必须保留
PROTECTED_WORDS = frozenset(
    {
        "不", "未", "无", "禁止", "不得", "不应", "不能", "除外", "除非",
        "至少", "最多", "低于", "超过", "以上", "以下", "别", "莫", "非",
    }
)


@lru_cache(maxsize=1)
def _ensure_jieba() -> None:
    """进程内一次性初始化：加载业务词典（之后 jieba 全局可用）。"""
    jieba.setLogLevel(60)  # 关闭 jieba 的 logger 输出
    if DICT_DIR.is_dir():
        for path in sorted(DICT_DIR.glob("*.dict")):
            jieba.load_userdict(str(path))


@lru_cache(maxsize=1)
def load_stopwords() -> frozenset[str]:
    """加载停用词并剔除受保护词（否定 / 条件词永不进停用表）。"""
    words: set[str] = set()
    if STOPWORDS_DIR.is_dir():
        for path in sorted(STOPWORDS_DIR.glob("*.txt")):
            for line in path.read_text(encoding="utf-8").splitlines():
                word = line.strip()
                if word and not word.startswith("#"):
                    words.add(word)
    return frozenset(words - PROTECTED_WORDS)


def resource_fingerprint() -> str:
    """词典与停用词的内容指纹：改词典 = 指纹变 = 自动触发索引重建。"""
    digest = hashlib.sha256()
    for directory in (DICT_DIR, STOPWORDS_DIR):
        if directory.is_dir():
            for path in sorted(directory.rglob("*")):
                if path.is_file():
                    digest.update(str(path).encode("utf-8"))
                    digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def tokenize(text: str) -> list[str]:
    """jieba 精确模式分词（HMM 关闭），不过滤停用词。"""
    _ensure_jieba()
    return [t for t in jieba.lcut(text, HMM=False) if t.strip()]


def content_terms(text: str) -> list[str]:
    """BM25 和关键词用的词项：分词后过滤停用词与纯标点。"""
    _ensure_jieba()
    stopwords = load_stopwords()
    terms: list[str] = []
    for token in jieba.lcut(text, HMM=False):
        token = token.strip()
        if not token or token in stopwords:
            continue
        if all(unicodedata.category(ch).startswith(("P", "Z", "C")) for ch in token):
            continue  # 整个词都是标点/符号/控制字符，不要
        terms.append(token)
    return terms
