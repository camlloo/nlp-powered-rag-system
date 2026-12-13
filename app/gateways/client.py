"""模型网关的公共部分：token 用量与 OpenAI 兼容客户端的构造。"""

from __future__ import annotations

from dataclasses import dataclass

from openai import AsyncOpenAI

from app.core.config import Settings
from app.gateways.errors import ModelAuthError


@dataclass
class TokenUsage:
    """一次（或累计多次）模型调用的 token 用量。"""

    prompt_tokens: int = 0
    total_tokens: int = 0

    def __add__(self, other: TokenUsage) -> TokenUsage:
        return TokenUsage(
            prompt_tokens=self.prompt_tokens + other.prompt_tokens,
            total_tokens=self.total_tokens + other.total_tokens,
        )

    @classmethod
    def of(cls, usage) -> TokenUsage:
        """从 SDK 响应的 usage 对象读取；字段缺失或为空按 0 计。"""
        return cls(
            prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            total_tokens=getattr(usage, "total_tokens", 0) or 0,
        )


def build_client(settings: Settings) -> AsyncOpenAI:
    """模型凭证未配置时直接报错；SDK 自带重试关闭，重试统一由网关控制。"""
    if not settings.model_configured:
        raise ModelAuthError("MODEL_BASE_URL / DASHSCOPE_API_KEY 未配置")
    return AsyncOpenAI(
        api_key=settings.dashscope_api_key,
        base_url=settings.model_base_url,
        timeout=settings.model_timeout_seconds,
        max_retries=0,
    )
