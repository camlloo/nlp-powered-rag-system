"""评测用的模型能力：一律复用 app/ 的系统网关，不另建客户端。

- 裁判与裸模型基线 → get_chat_gateway()（与生产同一套重试/关思考/输出上限）；
- 向量化 → SystemEmbeddings：LangChain Embeddings 接口对系统 EmbeddingGateway
  的同步适配（asyncio.run 桥接），供 QA 维度的余弦指标与 RAGAS 使用。

构造这些对象只建客户端、不发网络请求；真实调用发生在各评测维度执行时。
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import time


def make_judge():
    """裁判用系统自己的问答网关：思考模式关闭、重试、输出上限全部来自
    生产同一份实现，评测参数与生成答案的参数天然一致，不再靠注释人工对齐。"""
    from app.core.config import get_settings
    from app.gateways.factory import get_chat_gateway

    s = get_settings()
    if not s.model_configured:
        sys.exit("评测裁判需要真实模型凭证：请在 .env 配置 MODEL_BASE_URL / DASHSCOPE_API_KEY")
    return get_chat_gateway()


def ask_judge(chat, system_prompt: str, user_prompt: str, retries: int = 2) -> dict:
    """让裁判输出单 JSON。瞬断由网关内置重试兜底，这里只对 JSON 解析失败
    重试；仍失败返回 parse_error，不让单条失败击穿整个评测维度。"""
    last_raw = ""
    for _ in range(retries + 1):
        try:
            result = asyncio.run(chat.generate(
                system_prompt=system_prompt, user_payload=user_prompt,
                budget_scope_id="eval"))
            last_raw = result.content
        except Exception as exc:  # noqa: BLE001 - 百炼偶发连接重置
            last_raw = f"<invoke error {type(exc).__name__}>"
            time.sleep(2)
            continue
        # 裁判偶尔把 JSON 包在 ```json 代码块里或多说废话，
        # 用贪心花括号正则截出第一个 { 到最后一个 } 整段再解析
        m2 = re.search(r"\{.*\}", last_raw, re.S)
        if m2:
            try:
                obj = json.loads(m2.group(0))
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                pass
    return {"parse_error": last_raw[:200]}


def make_embeddings():
    """系统向量网关的 LangChain 适配：向量的真实生成是系统实现。

    网关是 async 接口而本脚本是同步代码，适配器内部用 asyncio.run 桥接；
    批量上限、输入校验、L2 归一化、重试、缓存全部由系统网关负责。
    子类化 LangChain 的 Embeddings 抽象基类，保证 RAGAS 的
    LangchainEmbeddingsWrapper 能直接包装。
    """
    from langchain_core.embeddings import Embeddings as LangchainEmbeddings

    from app.core.config import get_settings
    from app.gateways.factory import get_embedding_gateway

    s = get_settings()
    if not s.model_configured:
        sys.exit("评测向量化需要真实模型凭证：请在 .env 配置 MODEL_BASE_URL / DASHSCOPE_API_KEY")
    gateway = get_embedding_gateway()
    tenant_id = s.default_tenant_id

    class SystemEmbeddings(LangchainEmbeddings):
        """async 系统网关 -> 同步 LangChain 接口（asyncio.run 桥接）。"""

        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            result = asyncio.run(gateway.embed_texts(
                list(texts), tenant_id=tenant_id, budget_scope_id="eval"))
            return result.vectors.tolist()

        def embed_query(self, text: str) -> list[float]:
            return self.embed_documents([text])[0]

    return SystemEmbeddings()


def cosine(a: list[float], b: list[float]) -> float:
    """余弦相似度；系统网关输出的向量已 L2 归一化，点积即余弦。

    读法：两段文字语义同向接近 1，毫不相干接近 0。
    """
    return sum(x * y for x, y in zip(a, b, strict=False))
