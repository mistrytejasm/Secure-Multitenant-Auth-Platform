"""LLM routing: local Ollama first, Groq as fallback, with circuit breakers.

Order: ``LLM_PRIMARY_PROVIDER`` then ``LLM_FALLBACK_PROVIDER``.

When do we fall back?
* connection refused / timeout / network error (Ollama not running, model
  loading too long),
* HTTP 429 or 5xx, or 404 (model not pulled),
* the provider's circuit breaker is open.

Streaming falls back **only before the first token**. Once tokens reached the
user, switching models mid-answer would produce a stitched, inconsistent
answer, so a mid-stream failure is reported as an error instead.

Circuit breaker (per process, per provider): after
``LLM_CIRCUIT_FAILURE_THRESHOLD`` consecutive failures the provider is
skipped for ``LLM_CIRCUIT_RESET_SECONDS``; then one trial request is allowed
("half-open"). This keeps every request from paying a 5-second connect
timeout while the local model server is down.
"""

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx

from app.core.config import settings
from app.core.exceptions import UpstreamError
from app.core.metrics import llm_fallbacks, llm_latency, provider_errors, tokens_used
from app.llm.providers import GroqProvider, LLMResponse, OllamaProvider, ProviderNotConfigured, StreamEvent

logger = logging.getLogger(__name__)


_warned_unconfigured: set[str] = set()


@dataclass
class CircuitBreaker:
    failures: int = 0
    open_until: float = 0.0

    def allow(self) -> bool:
        return time.monotonic() >= self.open_until

    def success(self) -> None:
        self.failures = 0
        self.open_until = 0.0

    def failure(self) -> None:
        self.failures += 1
        if self.failures >= settings.LLM_CIRCUIT_FAILURE_THRESHOLD:
            self.open_until = time.monotonic() + settings.LLM_CIRCUIT_RESET_SECONDS


def _fallback_worthy(exc: BaseException) -> bool:
    if isinstance(exc, (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError, TimeoutError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in (404, 408, 429) or exc.response.status_code >= 500
    return False


def _build(name: str, http: httpx.AsyncClient):
    if name == "ollama":
        return OllamaProvider(http)
    if name == "groq":
        return GroqProvider(http)
    return None


class LLMRouter:
    """Ordered list of providers with per-provider circuit breakers."""

    def __init__(self, http: httpx.AsyncClient):
        self.providers = []
        for name in (settings.LLM_PRIMARY_PROVIDER, settings.LLM_FALLBACK_PROVIDER):
            if name == "none" or any(p.name == name for p in self.providers):
                continue
            try:
                provider = _build(name, http)
            except ProviderNotConfigured as exc:
                if name not in _warned_unconfigured:  # once per process, not per request/task
                    _warned_unconfigured.add(name)
                    logger.warning(
                        "LLM provider not configured", extra={"provider": name, "reason": str(exc)}
                    )
                continue
            if provider is not None:
                self.providers.append(provider)
        self.breakers = {p.name: CircuitBreaker() for p in self.providers}
        self._sem = asyncio.Semaphore(settings.LLM_MAX_CONCURRENCY)

    def _candidates(self):
        allowed = [p for p in self.providers if self.breakers[p.name].allow()]
        # If every breaker is open, still try them all rather than refusing outright.
        return allowed or list(self.providers)

    def _record(self, provider, response_usage, operation: str) -> None:
        tokens_used.add(
            response_usage.input_tokens,
            {"operation": operation, "provider": provider.name, "direction": "input"},
        )
        tokens_used.add(
            response_usage.output_tokens,
            {"operation": operation, "provider": provider.name, "direction": "output"},
        )
        llm_latency.record(response_usage.latency_ms, {"provider": provider.name, "operation": operation})

    async def generate(
        self,
        messages: list[dict],
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
        operation: str = "llm_answer",
    ) -> LLMResponse:
        """One-shot completion with fallback. Raises :class:`UpstreamError` if all fail."""
        last: BaseException | None = None
        for i, provider in enumerate(self._candidates()):
            try:
                async with self._sem:
                    resp = await provider.generate(
                        messages,
                        max_tokens or settings.LLM_MAX_OUTPUT_TOKENS,
                        settings.LLM_TEMPERATURE if temperature is None else temperature,
                    )
                self.breakers[provider.name].success()
                self._record(provider, resp.usage, operation)
                if i > 0:
                    llm_fallbacks.add(1, {"to": provider.name})
                return resp
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                last = exc
                provider_errors.add(1, {"provider": provider.name, "error": type(exc).__name__})
                self.breakers[provider.name].failure()
                logger.warning(
                    "LLM provider failed",
                    extra={"provider": provider.name, "error": type(exc).__name__, "op": operation},
                )
                if not _fallback_worthy(exc):
                    break
        raise UpstreamError("The language model is unavailable. Please try again.") from last

    async def stream(
        self,
        messages: list[dict],
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
        operation: str = "llm_answer",
    ) -> AsyncIterator[StreamEvent]:
        """Stream tokens, falling back only if a provider fails before its first token.

        The first event yielded is ``StreamEvent("provider", meta={...})`` so the
        caller knows which model is answering.
        """
        last: BaseException | None = None
        for i, provider in enumerate(self._candidates()):
            started = False
            try:
                async with self._sem:
                    yield StreamEvent(
                        "provider",
                        meta={"provider": provider.name, "model": provider.model, "fallback": i > 0},
                    )
                    async for event in provider.stream(
                        messages,
                        max_tokens or settings.LLM_MAX_OUTPUT_TOKENS,
                        settings.LLM_TEMPERATURE if temperature is None else temperature,
                    ):
                        if event.kind == "token":
                            started = True
                        if event.kind == "done" and event.usage:
                            self._record(provider, event.usage, operation)
                        yield event
                self.breakers[provider.name].success()
                if i > 0:
                    llm_fallbacks.add(1, {"to": provider.name})
                return
            except (asyncio.CancelledError, GeneratorExit):
                raise
            except Exception as exc:
                last = exc
                provider_errors.add(1, {"provider": provider.name, "error": type(exc).__name__})
                self.breakers[provider.name].failure()
                logger.warning(
                    "LLM stream failed",
                    extra={"provider": provider.name, "error": type(exc).__name__, "started": started},
                )
                if started or not _fallback_worthy(exc):
                    break
        raise UpstreamError("The language model is unavailable. Please try again.") from last
