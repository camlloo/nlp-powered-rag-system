"""向量模型网关：批量、校验、L2 归一化、缓存与用量记录。

- 批量每次不超过 10 条，按返回项 index 恢复输入顺序，校验缺项/重复；
- 对每个返回向量校验长度、有限浮点值和非零范数，然后 L2 归一化；
- 输入预算按 UTF-8 字节数保守校验，禁止静默截断；
- 缓存键包含租户、模型、维度、输入模板版本与输入文本的 SHA-256，
  正文相同但标题不同不会复用。
"""

from __future__ import annotations

import hashlib
from collections import OrderedDict
from dataclasses import dataclass, field

import numpy as np
from openai import AsyncOpenAI

from app.core.config import Settings, get_settings
from app.gateways.budget import GLOBAL_SCOPE, BudgetTracker
from app.gateways.client import TokenUsage, build_client
from app.gateways.errors import ModelInputTooLong, ModelResponseInvalid
from app.gateways.retry import with_retries

EMBEDDING_BATCH_LIMIT = 10  # 百炼接口单次最多 10 条
INPUT_TEMPLATE_VERSION = "v1"  # 与 nlp.pipeline 的 embedding_input 模板对应

__all__ = [
    "EMBEDDING_BATCH_LIMIT",
    "INPUT_TEMPLATE_VERSION",
    "EmbeddingGateway",
    "EmbeddingResult",
    "TokenUsage",
    "VectorCache",
]


@dataclass
class EmbeddingResult:
    vectors: np.ndarray  # (n, dim) float32，已 L2 归一化
    usage: TokenUsage
    cache_hits: int = 0


@dataclass
class _CacheLookup:
    """一批输入的缓存查询结果：哪些已有向量，哪些需要调用模型。"""

    keys: list[str]  # 与输入一一对应的缓存键
    texts: dict[str, str] = field(default_factory=dict)  # 去重后的输入：键 → 文本
    vectors: dict[str, np.ndarray] = field(default_factory=dict)  # 已有向量的键
    pending: list[str] = field(default_factory=list)  # 未命中缓存、需调用模型的键
    hits: int = 0


class VectorCache:
    """进程内 LRU 缓存；数据库是唯一持久化来源，缓存可随时重建。"""

    def __init__(self, max_entries: int) -> None:
        self._max = max_entries
        self._entries: OrderedDict[str, np.ndarray] = OrderedDict()

    def get(self, key: str) -> np.ndarray | None:
        vec = self._entries.get(key)
        if vec is not None:
            self._entries.move_to_end(key)
        return vec

    def put(self, key: str, vec: np.ndarray) -> None:
        self._entries[key] = vec
        self._entries.move_to_end(key)
        while len(self._entries) > self._max:
            self._entries.popitem(last=False)


class EmbeddingGateway:
    def __init__(
        self,
        client: AsyncOpenAI,
        *,
        settings: Settings,
        budget: BudgetTracker | None = None,
    ) -> None:
        self._client = client
        self._settings = settings
        self._budget = budget
        self._cache = VectorCache(settings.vector_cache_max_entries)

    @classmethod
    def from_settings(
        cls, settings: Settings | None = None, *, budget: BudgetTracker | None = None
    ) -> EmbeddingGateway:
        settings = settings or get_settings()
        return cls(build_client(settings), settings=settings, budget=budget)

    async def embed_texts(
        self,
        texts: list[str],
        *,
        tenant_id: int,
        budget_scope_id: str = GLOBAL_SCOPE,
        template_version: str = INPUT_TEMPLATE_VERSION,
    ) -> EmbeddingResult:
        """批量生成向量：结果顺序与输入一致，向量已 L2 归一化。"""
        if not texts:
            return EmbeddingResult(
                np.empty((0, self._settings.embedding_dim), dtype=np.float32), TokenUsage()
            )
        self._check_inputs(texts)
        lookup = self._lookup_cache(texts, tenant_id, template_version)
        self._reserve_budget(lookup, budget_scope_id)
        usage = await self._embed_pending(lookup, budget_scope_id)
        matrix = np.stack([lookup.vectors[k] for k in lookup.keys]).astype(np.float32)
        return EmbeddingResult(matrix, usage, lookup.hits)

    async def embed_query(
        self, text: str, *, tenant_id: int, template_version: str = INPUT_TEMPLATE_VERSION
    ) -> np.ndarray:
        """查询向量；超时/不可用时抛 EmbeddingUnavailable，检索侧降级 BM25。"""
        result = await self.embed_texts(
            [text], tenant_id=tenant_id, template_version=template_version
        )
        return result.vectors[0]

    # ---------------------------------------------------------------- 步骤

    def _check_inputs(self, texts: list[str]) -> None:
        limit = self._settings.embedding_input_max_bytes
        for text in texts:
            if not isinstance(text, str) or not text:
                raise ValueError("embedding 输入必须为非空字符串")
            size = len(text.encode("utf-8"))
            if size > limit:
                raise ModelInputTooLong(f"输入 {size} 字节超过预算 {limit}")

    def _lookup_cache(
        self, texts: list[str], tenant_id: int, template_version: str
    ) -> _CacheLookup:
        lookup = _CacheLookup(
            keys=[self._cache_key(tenant_id, template_version, text) for text in texts]
        )
        for key, text in zip(lookup.keys, texts, strict=True):
            if key in lookup.texts:
                continue  # 请求内去重
            lookup.texts[key] = text
            cached = self._cache.get(key)
            if cached is None:
                lookup.pending.append(key)
            else:
                lookup.vectors[key] = cached
                lookup.hits += 1
        return lookup

    def _reserve_budget(self, lookup: _CacheLookup, budget_scope_id: str) -> None:
        """调用前按 UTF-8 字节数 / 3 粗估 token，检查预算；只对未命中的输入计。"""
        if not self._budget or not lookup.pending:
            return
        size = sum(len(lookup.texts[k].encode("utf-8")) for k in lookup.pending)
        estimate = size // 3 + len(lookup.pending)
        self._budget.ensure_within(estimated_tokens=max(1, estimate), scope_id=budget_scope_id)

    async def _embed_pending(self, lookup: _CacheLookup, budget_scope_id: str) -> TokenUsage:
        """未命中的输入分批调用模型，结果写入缓存。"""
        usage = TokenUsage()
        for start in range(0, len(lookup.pending), EMBEDDING_BATCH_LIMIT):
            batch_keys = lookup.pending[start : start + EMBEDDING_BATCH_LIMIT]
            batch = [lookup.texts[key] for key in batch_keys]
            vectors, batch_usage = await with_retries(
                lambda batch=batch: self._call(batch), settings=self._settings
            )
            usage = usage + batch_usage
            for key, vec in zip(batch_keys, vectors, strict=True):
                lookup.vectors[key] = vec
                self._cache.put(key, vec)
            self._charge(batch_usage.total_tokens, budget_scope_id)
        return usage

    def _charge(self, tokens: int, budget_scope_id: str) -> None:
        if self._budget:
            self._budget.add(tokens=tokens, scope_id=budget_scope_id)

    def _cache_key(self, tenant_id: int, template_version: str, text: str) -> str:
        raw = (
            f"{tenant_id}|{self._settings.embedding_model}|"
            f"{self._settings.embedding_dim}|{template_version}|{text}"
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    async def _call(self, batch: list[str]) -> tuple[np.ndarray, TokenUsage]:
        response = await self._client.embeddings.create(
            model=self._settings.embedding_model,
            input=list(batch),
            dimensions=self._settings.embedding_dim,
            encoding_format="float",
        )
        # 按返回项 index 恢复输入顺序，索引必须是 0..n-1 的完整排列
        items = sorted(response.data, key=lambda x: x.index)
        indices = [item.index for item in items]
        if indices != list(range(len(batch))):
            raise ModelResponseInvalid(f"embedding 返回索引缺项或重复：{indices}")
        return self._validated_vectors(items, len(batch)), TokenUsage.of(response.usage)

    def _validated_vectors(self, items, count: int) -> np.ndarray:
        """校验形状、有限值与范数，返回 L2 归一化后的矩阵。"""
        dim = self._settings.embedding_dim
        vectors = np.asarray([item.embedding for item in items], dtype=np.float32)
        if vectors.shape != (count, dim):
            raise ModelResponseInvalid(f"embedding 维度不符：{vectors.shape} != ({count}, {dim})")
        if not np.isfinite(vectors).all():
            raise ModelResponseInvalid("embedding 含非有限值")
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        if not np.isfinite(norms).all() or (norms <= 0).any():
            raise ModelResponseInvalid("embedding 范数无效")
        return vectors / norms
