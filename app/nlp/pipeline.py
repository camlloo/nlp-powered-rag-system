"""NLP 流水线编排：解析结果进来，可直接入库的块出去。

    清洗 -> 切块 -> 配关键词 -> 去重 -> 拼向量输入

全程不调用任何模型，纯规则，跑多少遍结果都一样。pipeline_version 是
整条流水线的指纹（规则版本 + 词典指纹 + 切块参数）：任何规则或词典
变了指纹就变，下游据此判断哪些块需要重算——这是向量缓存复用和索引
幂等重建的基础。

PDF 的页眉页脚剔除在切块前做（原位改写），切块拿到的就是干净文本。
"""

from __future__ import annotations

import hashlib

from app.core.config import Settings, get_settings
from app.nlp import chunker, cleaning, dedup, keywords, tokenizer
from app.schemas.contracts import ChunkDraft, ParsedDocument, PipelineResult

# 规则版本：清洗/分句/分词/切块任一规则语义变更时递增
# v3：词项通道 tokens 拼入标题路径词（重复一次，tf≥2），修复"名称仅出现在
# 标题、正文不含"类查询的 BM25 标题盲区（向量通道此前已含标题）。
RULES_VERSION = "3"


def pipeline_version(settings: Settings) -> str:
    """流水线指纹：规则版本 + 词典/停用词内容 + 切块参数的哈希。"""
    digest = hashlib.sha256()
    digest.update(RULES_VERSION.encode())
    digest.update(tokenizer.resource_fingerprint().encode())
    digest.update(
        f"{settings.chunk_max_chars}-{settings.chunk_overlap_chars}-"
        f"{settings.chunk_hard_max_chars}-{settings.chunk_min_chars}".encode()
    )
    return f"p{RULES_VERSION}_{digest.hexdigest()[:12]}"


def build_embedding_input(
    doc_title: str, title_path: list[str], content: str, settings: Settings
) -> str:
    """拼向量输入："文档标题 > 标题路径"做前缀 + 正文。

    标题和路径里连续重复的部分只留一份（比如 Markdown 首个 H1 就是
    文档标题）；前缀限长，防止超长标题吃掉向量输入的额度。
    """
    parts: list[str] = []
    for item in [doc_title, *title_path]:
        item = item.strip()
        if item and (not parts or parts[-1] != item):
            parts.append(item)
    prefix = " > ".join(parts)
    if len(prefix) > settings.embedding_title_prefix_chars:
        prefix = prefix[: settings.embedding_title_prefix_chars]
    return f"{prefix}\n{content}" if prefix else content


def run_pipeline(parsed: ParsedDocument, settings: Settings | None = None) -> PipelineResult:
    """流水线主入口：needs_review 直接原样返回；其余切块、配词、去重。"""
    settings = settings or get_settings()
    if parsed.quality and parsed.quality.needs_review:
        return PipelineResult(
            pipeline_version=pipeline_version(settings),
            chunks=[],
            needs_review=True,
            review_reasons=list(parsed.quality.reasons),
        )
    if parsed.fmt == "pdf":
        cleaning.remove_repeated_page_lines(parsed)  # 原位剔除页眉页脚

    drafts = _make_drafts(parsed, settings)
    _attach_keywords(drafts)
    drafts, duplicates_removed = _drop_duplicates(drafts)
    for draft in drafts:
        draft.embedding_input = build_embedding_input(
            parsed.title, draft.title_path, draft.content, settings
        )
    return PipelineResult(
        pipeline_version=pipeline_version(settings),
        chunks=drafts,
        duplicates_removed=duplicates_removed,
        # 近重复仅生成候选，不丢弃任何块
        near_duplicate_pairs=dedup.near_duplicate_pairs(
            [(i, d.search_text) for i, d in enumerate(drafts)]
        ),
        needs_review=False,
        review_reasons=[],
    )


def _make_drafts(parsed: ParsedDocument, settings: Settings) -> list[ChunkDraft]:
    """切块并配检索词；标题路径词重复计一次，让它权重翻倍。

    这样做是修"名称只出现在标题里"的盲区：正文不含这个词时，普通
    分词只有标题路径里那一次，权重太低；翻倍后 BM25 能召回了
    （向量通道本来就带标题，两边口径也对齐了）。
    """
    drafts: list[ChunkDraft] = []
    for piece in chunker.chunk_document(parsed, settings):
        search_text = cleaning.normalize_search_text(cleaning.clean_display_text(piece.content))
        title_terms = tokenizer.content_terms(
            cleaning.normalize_search_text(" > ".join(piece.title_path))
        )
        drafts.append(
            ChunkDraft(
                content=piece.content,
                search_text=search_text,
                embedding_input="",
                tokens=title_terms + title_terms + tokenizer.content_terms(search_text),
                keywords=[],
                title_path=piece.title_path,
                source_locator=_locator(parsed.fmt, piece.locators),
            )
        )
    return drafts


def _attach_keywords(drafts: list[ChunkDraft]) -> None:
    """给每块配关键词（全库 IDF 一次性算好再逐块抽）。"""
    keyword_lists = keywords.extract_keywords([d.tokens for d in drafts])
    for draft, kws in zip(drafts, keyword_lists, strict=False):
        draft.keywords = kws


def _drop_duplicates(drafts: list[ChunkDraft]) -> tuple[list[ChunkDraft], int]:
    """检索文本完全相同的块只留第一个；返回 (保留的块, 剔除数)。"""
    seen: set[bytes] = set()
    unique: list[ChunkDraft] = []
    for draft in drafts:
        digest = dedup.text_sha256(draft.search_text)
        if digest not in seen:
            seen.add(digest)
            unique.append(draft)
    return unique, len(drafts) - len(unique)


def _locator(fmt: str, block_locators: list[dict]) -> dict:
    """块定位收敛成可引用的原文位置：保留类型和首末定位。"""
    spans = [block_locators[0]] if block_locators else []
    if len(block_locators) > 1:
        spans.append(block_locators[-1])
    return {"type": fmt, "spans": spans}
