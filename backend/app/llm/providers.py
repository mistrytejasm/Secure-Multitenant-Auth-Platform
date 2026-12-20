"""LLM providers: local Ollama and Groq (OpenAI-compatible), one interface.

Both providers support a one-shot ``generate`` and a token ``stream``, and
both report exact token usage from the provider's own counters:

* Ollama: ``prompt_eval_count`` (input) and ``eval_count`` (output) in the
  final message.
* Groq: ``usage`` (or ``x_groq.usage``) in the final stream chunk.

Thinking models (Qwen3.5) are called with ``think: false`` - RAG answers need
grounded text, not hidden reasoning tokens that add latency and cost.

Connection pooling: providers share the process-wide ``httpx.AsyncClient``,
which keeps TCP/TLS connections open between requests.
"""

import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import httpx

from app.core.config import settings
from app.core.retry import TokenUsage


class ProviderNotConfigured(Exception):
    """The provider lacks required configuration (e.g. no API key)."""


@dataclass
class LLMResponse:
    text: str
    usage: TokenUsage
    provider: str
    model: str


@dataclass
class StreamEvent:
    """``kind`` is ``token`` (``text`` holds the delta) or ``done`` (``usage`` set)."""

    kind: str
    text: str = ""
    usage: TokenUsage | None = None
    meta: dict = field(default_factory=dict)


def _timeout() -> httpx.Timeout:
    # Short connect timeout: if the local model server is down we fail over fast.
    return httpx.Timeout(settings.LLM_TIMEOUT_SECONDS, connect=settings.LLM_CONNECT_TIMEOUT_SECONDS)


class OllamaProvider:
    name = "ollama"

    def __init__(self, http: httpx.AsyncClient, model: str | None = None):
        self.http = http
        self.model = model or settings.OLLAMA_CHAT_MODEL

    def _body(self, messages: list[dict], max_tokens: int, temperature: float, stream: bool) -> dict:
        return {
            "model": self.model,
            "messages": messages,
            "stream": stream,
            "think": False,
            "keep_alive": settings.OLLAMA_KEEP_ALIVE,
            "options": {"temperature": temperature, "num_predict": max_tokens, "num_ctx": 8192},
        }

    async def generate(self, messages: list[dict], max_tokens: int, temperature: float) -> LLMResponse:
        start = time.perf_counter()
        r = await self.http.post(
            f"{settings.OLLAMA_BASE_URL}/api/chat",
            json=self._body(messages, max_tokens, temperature, False),
            timeout=_timeout(),
        )
        r.raise_for_status()
        data = r.json()
        usage = TokenUsage(
            self.name,
            self.model,
            int(data.get("prompt_eval_count") or 0),
            int(data.get("eval_count") or 0),
            int((time.perf_counter() - start) * 1000),
        )
        return LLMResponse(data.get("message", {}).get("content", ""), usage, self.name, self.model)

    async def stream(
        self, messages: list[dict], max_tokens: int, temperature: float
    ) -> AsyncIterator[StreamEvent]:
        start = time.perf_counter()
        async with self.http.stream(
            "POST",
            f"{settings.OLLAMA_BASE_URL}/api/chat",
            json=self._body(messages, max_tokens, temperature, True),
            timeout=_timeout(),
        ) as r:
            r.raise_for_status()
            async for line in r.aiter_lines():
                if not line.strip():
                    continue
                data = json.loads(line)
                if data.get("error"):
                    raise httpx.HTTPStatusError(data["error"], request=r.request, response=r)
                delta = data.get("message", {}).get("content", "")
                if delta:
                    yield StreamEvent("token", delta)
                if data.get("done"):
                    yield StreamEvent(
                        "done",
                        usage=TokenUsage(
                            self.name,
                            self.model,
                            int(data.get("prompt_eval_count") or 0),
                            int(data.get("eval_count") or 0),
                            int((time.perf_counter() - start) * 1000),
                        ),
                        meta={"finish_reason": data.get("done_reason")},
                    )
                    return


class GroqProvider:
    """Groq's OpenAI-compatible chat completions API."""

    name = "groq"

    def __init__(self, http: httpx.AsyncClient, model: str | None = None):
        if not settings.GROQ_API_KEY:
            raise ProviderNotConfigured("GROQ_API_KEY is not set")
        self.http = http
        self.model = model or settings.GROQ_CHAT_MODEL

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {settings.GROQ_API_KEY}"}

    def _body(self, messages: list[dict], max_tokens: int, temperature: float, stream: bool) -> dict:
        body = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if stream:
            body["stream"] = True
            body["stream_options"] = {"include_usage": True}
        return body

    async def generate(self, messages: list[dict], max_tokens: int, temperature: float) -> LLMResponse:
        start = time.perf_counter()
        r = await self.http.post(
            f"{settings.GROQ_BASE_URL}/chat/completions",
            json=self._body(messages, max_tokens, temperature, False),
            headers=self._headers(),
            timeout=_timeout(),
        )
        r.raise_for_status()
        data = r.json()
        u = data.get("usage") or {}
        usage = TokenUsage(
            self.name,
            self.model,
            int(u.get("prompt_tokens") or 0),
            int(u.get("completion_tokens") or 0),
            int((time.perf_counter() - start) * 1000),
        )
        return LLMResponse(data["choices"][0]["message"].get("content") or "", usage, self.name, self.model)

    async def stream(
        self, messages: list[dict], max_tokens: int, temperature: float
    ) -> AsyncIterator[StreamEvent]:
        start = time.perf_counter()
        usage: dict = {}
        async with self.http.stream(
            "POST",
            f"{settings.GROQ_BASE_URL}/chat/completions",
            json=self._body(messages, max_tokens, temperature, True),
            headers=self._headers(),
            timeout=_timeout(),
        ) as r:
            r.raise_for_status()
            async for line in r.aiter_lines():
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                data = json.loads(payload)
                usage = data.get("usage") or (data.get("x_groq") or {}).get("usage") or usage
                for choice in data.get("choices", []):
                    delta = (choice.get("delta") or {}).get("content")
                    if delta:
                        yield StreamEvent("token", delta)
        yield StreamEvent(
            "done",
            usage=TokenUsage(
                self.name,
                self.model,
                int(usage.get("prompt_tokens") or 0),
                int(usage.get("completion_tokens") or 0),
                int((time.perf_counter() - start) * 1000),
            ),
        )


def cost_usd(usage: TokenUsage) -> float:
    """Cost from configured per-million-token prices (local models are free)."""
    if usage.provider != "groq":
        return 0.0
    return round(
        usage.input_tokens * settings.GROQ_INPUT_PRICE_PER_MTOK / 1e6
        + usage.output_tokens * settings.GROQ_OUTPUT_PRICE_PER_MTOK / 1e6,
        6,
    )
