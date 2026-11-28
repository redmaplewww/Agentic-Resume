"""LLM 客户端：任何 OpenAI 兼容端点（DeepSeek、GLM、中转……），支持流式与工具调用。

凭据只来自环境变量。对外抛出的错误一律换成不带细节的友好文案，原始异常只进日志。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import AsyncIterator

log = logging.getLogger("luwen.llm")


class LLMError(Exception):
    def __init__(self, message: str, code: str = "llm_error"):
        super().__init__(message)
        self.message, self.code = message, code


@dataclass
class StreamResult:
    text: str = ""
    reasoning: str = ""
    tool_calls: list[dict] = field(default_factory=list)
    usage: dict | None = None
    finish_reason: str = ""


def friendly_error(exc: Exception) -> LLMError:
    import openai

    if isinstance(exc, openai.AuthenticationError):
        return LLMError("AI 服务的凭据无效，请联系候选人检查配置。", "auth")
    if isinstance(exc, openai.RateLimitError):
        return LLMError("AI 服务繁忙，稍等几秒再试一次。", "rate_limit")
    if isinstance(exc, openai.APITimeoutError):
        return LLMError("AI 服务响应超时，请再问一次。", "timeout")
    if isinstance(exc, openai.APIConnectionError):
        return LLMError("连不上 AI 服务，请检查网络后重试。", "connection")
    if isinstance(exc, openai.BadRequestError):
        return LLMError("这个问题 AI 服务没有接受，换个说法再试。", "bad_request")
    log.exception("LLM 调用失败")
    return LLMError("AI 服务这次没有答上来，请再试一次。", "error")


class LLM:
    def __init__(self, api_key: str, base_url: str, model: str):
        self.model = model
        self.base_url = base_url
        self.client = None
        if api_key:
            from openai import AsyncOpenAI

            self.client = AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=150.0, max_retries=1)

    @property
    def available(self) -> bool:
        return self.client is not None

    def require(self) -> None:
        if self.client is None:
            raise LLMError("AI 服务还没有配置凭据，暂时不能回答。", "not_configured")

    async def stream(self, messages: list[dict], tools: list[dict] | None = None,
                     temperature: float = 0.3) -> AsyncIterator[tuple[str, object]]:
        """依次产出 ("text", 增量) / ("reasoning", 增量)，最后以 ("done", StreamResult) 结束。"""
        self.require()
        result = StreamResult()
        pending: dict[int, dict] = {}
        kwargs = {"stream_options": {"include_usage": True}} if tools else {}
        try:
            stream = await self.client.chat.completions.create(
                model=self.model, messages=messages, tools=tools, temperature=temperature,
                stream=True, **kwargs,
            )
            async for ch in stream:
                if getattr(ch, "usage", None):
                    result.usage = ch.usage.model_dump()
                if not ch.choices:
                    continue
                choice = ch.choices[0]
                if choice.finish_reason:
                    result.finish_reason = choice.finish_reason
                d = choice.delta
                if d is None:
                    continue
                if d.content:
                    result.text += d.content
                    yield "text", d.content
                rc = getattr(d, "reasoning_content", None)
                if rc:
                    result.reasoning += rc
                    yield "reasoning", rc
                for tc in d.tool_calls or []:
                    slot = pending.setdefault(tc.index, {"id": "", "name": "", "args": ""})
                    if tc.id:
                        slot["id"] = tc.id
                    if tc.function and tc.function.name:
                        slot["name"] += tc.function.name
                    if tc.function and tc.function.arguments:
                        slot["args"] += tc.function.arguments
        except LLMError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise friendly_error(exc) from exc

        for idx in sorted(pending):
            tc = pending[idx]
            try:
                args = json.loads(tc["args"] or "{}")
            except json.JSONDecodeError:
                args = {}
            result.tool_calls.append({"id": tc["id"] or f"call_{idx}", "name": tc["name"], "args": args})
        yield "done", result

    async def complete_json(self, messages: list[dict], temperature: float = 0.2) -> dict:
        self.require()
        try:
            r = await self.client.chat.completions.create(
                model=self.model, messages=messages, temperature=temperature,
                response_format={"type": "json_object"},
            )
            content = (r.choices[0].message.content or "").strip()
            if content.startswith("```"):
                content = content.strip("`")
                content = content[content.find("{"):]
            return json.loads(content)
        except LLMError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise friendly_error(exc) from exc
