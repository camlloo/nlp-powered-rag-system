"""问答模型网关：关闭思考模式，校验 finish_reason。

生成失败抛 GenerationUnavailable，调用方保留已检索来源，不把错误伪装成答案；
finish_reason 非 stop 属于业务层可重生成一次的范畴，网关只如实报告。
"""

from __future__ import annotations

from dataclasses import dataclass

from openai import AsyncOpenAI

from app.core.config import Settings, get_settings
from app.gateways.budget import GLOBAL_SCOPE, BudgetTracker
from app.gateways.client import TokenUsage, build_client
from app.gateways.errors import (
    GenerationIncomplete,
    GenerationUnavailable,
    ModelResponseInvalid,
)
from app.gateways.retry import with_retries

__all__ = ["ChatGateway", "ChatResult", "TokenUsage"]


@dataclass
class ChatResult:
    content: str
    finish_reason: str
    usage: TokenUsage


class ChatGateway:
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

    @classmethod
    def from_settings(
        cls, settings: Settings | None = None, *, budget: BudgetTracker | None = None
    ) -> ChatGateway:
        settings = settings or get_settings()
        return cls(build_client(settings), settings=settings, budget=budget)

    async def generate(
        self,
        *,
        system_prompt: str,
        user_payload: str,
        max_tokens: int | None = None,
        budget_scope_id: str = GLOBAL_SCOPE,
    ) -> ChatResult:
        """生成候选答案；调用成功不等于答案事实正确，校验由 generation 模块负责。"""
        self._reserve_budget(system_prompt, user_payload, budget_scope_id)
        response = await with_retries(
            lambda: self._request(system_prompt, user_payload, max_tokens),
            settings=self._settings,
        )
        choices = getattr(response, "choices", None)
        if not choices:
            raise ModelResponseInvalid("chat 响应缺少 choices")
        finish_reason = getattr(choices[0], "finish_reason", None)
        if finish_reason != "stop":
            raise GenerationIncomplete(f"finish_reason={finish_reason}")
        content = (choices[0].message.content or "").strip()
        if not content:
            raise GenerationIncomplete("生成内容为空")
        usage = TokenUsage.of(response.usage)
        self._charge(usage.total_tokens, budget_scope_id)
        return ChatResult(content, finish_reason, usage)

    async def generate_stream(
        self,
        *,
        system_prompt: str,
        user_payload: str,
        max_tokens: int | None = None,
        budget_scope_id: str = GLOBAL_SCOPE,
    ):
        """流式生成：异步产出 {"delta": str, "finish_reason": str|None}。

        重试只覆盖建连阶段（首块之前）；流开始后错误转为 GenerationUnavailable。
        token 用量优先取服务端经 stream_options 报告的值；兼容端点不支持时
        退回无 stream_options，并按已产出字符数记账。
        """
        self._reserve_budget(system_prompt, user_payload, budget_scope_id)
        stream = await self._open_stream(system_prompt, user_payload, max_tokens)

        total = 0
        finish_reason = None
        async for piece, reason, reported_total in self._read_stream(stream):
            finish_reason = reason or finish_reason
            if reported_total:
                total = reported_total
            if piece:
                total += len(piece)
                yield {"delta": piece, "finish_reason": None}

        if finish_reason != "stop":
            raise GenerationIncomplete(f"finish_reason={finish_reason}")
        self._charge(total, budget_scope_id)

    # ---------------------------------------------------------------- 步骤

    def _reserve_budget(
        self, system_prompt: str, user_payload: str, budget_scope_id: str
    ) -> None:
        """调用前按字符数 / 3 粗估 token，检查预算。"""
        if not self._budget:
            return
        estimate = (len(system_prompt) + len(user_payload)) // 3 + 1
        self._budget.ensure_within(estimated_tokens=estimate, scope_id=budget_scope_id)

    def _charge(self, tokens: int, budget_scope_id: str) -> None:
        if self._budget:
            self._budget.add(tokens=tokens, scope_id=budget_scope_id)

    def _request_args(
        self, system_prompt: str, user_payload: str, max_tokens: int | None
    ) -> dict:
        """一次补全请求的公共参数（流式与非流式共用）。"""
        return {
            "model": self._settings.chat_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_payload},
            ],
            "max_tokens": max_tokens or self._settings.chat_max_output_tokens,
            "extra_body": {"enable_thinking": False},  # 关闭思考模式
        }

    async def _request(
        self, system_prompt: str, user_payload: str, max_tokens: int | None
    ):
        return await self._client.chat.completions.create(
            **self._request_args(system_prompt, user_payload, max_tokens)
        )

    async def _open_stream(
        self, system_prompt: str, user_payload: str, max_tokens: int | None
    ):
        async def open(stream_options: dict | None):
            extra = {"stream_options": stream_options} if stream_options else {}
            return await self._client.chat.completions.create(
                **self._request_args(system_prompt, user_payload, max_tokens),
                stream=True,
                **extra,
            )

        def with_usage():
            return open({"include_usage": True})

        def without_usage():
            return open(None)

        try:
            return await with_retries(with_usage, settings=self._settings)
        except Exception as exc:  # noqa: BLE001  部分兼容端点不支持 stream_options
            if "stream_options" not in str(exc):
                raise
            return await with_retries(without_usage, settings=self._settings)

    async def _read_stream(self, stream):
        """逐块产出 (增量文本, 本块的 finish_reason, 服务端报告的累计 token)。

        后两项在没有时为 None；流中断转为 GenerationUnavailable。
        """
        try:
            async for chunk in stream:
                choices = getattr(chunk, "choices", None)
                if not choices:
                    # 只有 usage 的末块：不带文本，报告整次调用的累计用量
                    usage = getattr(chunk, "usage", None)
                    reported = (getattr(usage, "total_tokens", 0) or None) if usage else None
                    yield "", None, reported
                    continue
                delta = choices[0].delta
                piece = (getattr(delta, "content", None) or "") if delta else ""
                reason = getattr(choices[0], "finish_reason", None)
                yield piece, reason, None
        except Exception as exc:  # noqa: BLE001
            if isinstance(exc, (GenerationIncomplete, ModelResponseInvalid)):
                raise
            raise GenerationUnavailable(f"流式生成中断：{exc.__class__.__name__}") from exc
