"""Vendor-neutral LLM provider abstraction for Hermes.

Mirrors the :class:`hermes.core.bus.MessageBus` shape of ADR-002 -- an ABC, a
zero-dependency in-process implementation, and real backends in their own modules:

    LLMProvider (ABC) -> MockProvider           (this module, zero cost)
                      -> AnthropicProvider      (hermes.llm.anthropic_provider)
                      -> OpenAIProvider         (hermes.llm.openai_provider)

Two rules this module enforces rather than documents:

* **The call-context guard is a template method.** :meth:`LLMProvider.complete` is
  concrete and must not be overridden: it validates the call context and then
  delegates to the abstract :meth:`LLMProvider._complete`. Subclasses implement
  ``_complete`` only, so a future provider cannot forget the guard.
* **No credential ever reaches a request, a response or a log line.**
  :class:`LLMRequest` has no key field at all, and
  :meth:`LLMProvider.__repr__` redacts.

:func:`compute_cache_key` lives here, not in ``hermes.llm.cache``, because the key
is a property of the request: cache keys and request keys can then never diverge.

See ``docs/adr/ADR-017-llm-provider-abstraction.md``.
"""

from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from typing import Any

from hermes.core.logging import get_logger
from hermes.llm.router import (
    CallContext,
    ModelTier,
    TaskType,
    assert_context_allowed,
)

logger = get_logger(module="llm_provider")

#: Marker substituted for any redacted value in reprs and log output.
REDACTED = "***"


def compute_cache_key(
    *,
    template_id: str,
    template_version: str,
    tier: ModelTier,
    slots: dict[str, Any],
) -> str:
    """Derive the deterministic cache key for a templated request.

    The key is a SHA-256 digest over exactly four inputs: the template id, the
    template version, the tier and the slot values. Two semantically identical
    requests therefore share a key, and bumping a template version invalidates
    every cached response for it without an explicit purge.

    Args:
        template_id: Stable identifier of the prompt template.
        template_version: Version of that template.
        tier: The model tier the request will be sent to.
        slots: The slot values filled into the template.

    Returns:
        A 64-character lowercase hex digest.
    """
    payload = {
        "template_id": template_id,
        "template_version": template_version,
        "tier": str(tier),
        "slots": slots,
    }
    encoded = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class LLMRequest:
    """An immutable, fully rendered request to an LLM.

    There is deliberately **no** credential field: keys are read from settings
    inside the provider that needs them, so a request can be logged, serialized
    or persisted without leaking anything.

    Attributes:
        prompt: The rendered user prompt.
        system_prompt: The rendered system prompt.
        tier: The model tier chosen by the router.
        task_type: The task being performed.
        call_context: Where the call originates from.
        max_tokens: Upper bound on completion tokens.
        temperature: Sampling temperature.
        template_id: Identifier of the prompt template used.
        template_version: Version of the prompt template used.
        cache_key: Deterministic key from :func:`compute_cache_key`.
    """

    prompt: str
    system_prompt: str
    tier: ModelTier
    task_type: TaskType
    call_context: CallContext
    max_tokens: int = 1024
    temperature: float = 0.0
    template_id: str = ""
    template_version: str = ""
    cache_key: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable view of the request.

        Returns:
            A dict of every field, with enums flattened to their string values.
            Contains no credential because the dataclass has no credential field.
        """
        data = asdict(self)
        data["tier"] = str(self.tier)
        data["task_type"] = str(self.task_type)
        data["call_context"] = str(self.call_context)
        return data


@dataclass(frozen=True)
class LLMResponse:
    """An immutable response from an LLM.

    Field names match ``HistoricalPrediction.model_used`` / ``prompt_tokens`` /
    ``completion_tokens`` / ``llm_cost_usd`` in ``hermes.database.models`` (modulo
    the ``llm_`` prefix on the cost column) so Stage 4B can persist a response
    without a translation layer.

    Attributes:
        text: The completion text.
        model_used: The concrete model that produced it.
        prompt_tokens: Tokens consumed by the prompt.
        completion_tokens: Tokens produced in the completion.
        cost_usd: Provider-reported (or computed) cost in USD.
        cached: True when served from :mod:`hermes.llm.cache`.
        latency_ms: Round-trip latency in milliseconds.
        provider: Name of the provider that produced it.
    """

    text: str
    model_used: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    cached: bool = False
    latency_ms: int = 0
    provider: str = ""

    @property
    def total_tokens(self) -> int:
        """Prompt plus completion tokens."""
        return self.prompt_tokens + self.completion_tokens

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable view of the response.

        Returns:
            A dict of every field. Contains no credential.
        """
        return asdict(self)


class LLMProvider(ABC):
    """Abstract base class for every LLM provider.

    Subclasses implement :meth:`_complete` and :attr:`name`. They must **not**
    override :meth:`complete`, which is the template method carrying the
    call-context guard.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Short provider identifier, e.g. ``"mock"`` or ``"anthropic"``."""
        ...

    async def complete(self, request: LLMRequest) -> LLMResponse:
        """Run a request, refusing forbidden call contexts first.

        This method is final by contract: it exists so the loop/polling/scheduled
        prohibition cannot be omitted by a subclass. Override :meth:`_complete`
        instead.

        Args:
            request: The fully rendered request.

        Returns:
            The provider's response.

        Raises:
            DisallowedCallContextError: If the request's call context is
                forbidden. Raised *before* any provider work or SDK import.
        """
        assert_context_allowed(request.call_context)
        return await self._complete(request)

    @abstractmethod
    async def _complete(self, request: LLMRequest) -> LLMResponse:
        """Perform the provider-specific completion.

        Args:
            request: The fully rendered request, already context-checked.

        Returns:
            The provider's response.
        """
        ...

    def __repr__(self) -> str:
        """Return a representation that can never leak a credential."""
        return f"<{type(self).__name__} provider={self.name} api_key={REDACTED}>"

    def __str__(self) -> str:
        """Same redacted form as :meth:`__repr__`."""
        return self.__repr__()


class MockProvider(LLMProvider):
    """Deterministic, zero-cost provider used by every test and by default.

    Mirrors :class:`hermes.core.bus.InMemoryBus`: no third-party dependency, no
    network, no credential, and behaviour deterministic enough to assert on.
    ``cost_usd`` is always ``0.0`` and ``latency_ms`` always ``0`` so that a test
    suite can never move the credit budget or flake on timing.

    Args:
        canned: Optional mapping of cache key to canned completion text. Any key
            not present falls back to a deterministic synthesized response.
    """

    def __init__(self, canned: dict[str, str] | None = None) -> None:
        self._canned: dict[str, str] = dict(canned or {})
        self.call_count: int = 0

    @property
    def name(self) -> str:
        """Always ``"mock"``."""
        return "mock"

    async def _complete(self, request: LLMRequest) -> LLMResponse:
        """Return a deterministic response derived from the request.

        Args:
            request: The fully rendered request.

        Returns:
            A zero-cost :class:`LLMResponse` whose text is a pure function of the
            task type, tier and cache key.
        """
        self.call_count += 1
        text = self._canned.get(request.cache_key) or self._synthesize(request)
        response = LLMResponse(
            text=text,
            model_used=f"mock-{request.tier}",
            prompt_tokens=self._estimate_tokens(request.system_prompt + request.prompt),
            completion_tokens=self._estimate_tokens(text),
            cost_usd=0.0,
            cached=False,
            latency_ms=0,
            provider=self.name,
        )
        logger.debug(
            "llm_mock_completion",
            task_type=str(request.task_type),
            tier=str(request.tier),
            cache_key=request.cache_key,
            prompt_tokens=response.prompt_tokens,
            completion_tokens=response.completion_tokens,
            cost_usd=response.cost_usd,
        )
        return response

    @staticmethod
    def _synthesize(request: LLMRequest) -> str:
        """Build deterministic text that varies with the request's cache key."""
        return (
            f"[mock:{request.task_type}:{request.tier}] "
            f"key={request.cache_key[:16] or 'none'}"
        )

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        """Estimate tokens as one per four characters, at least one."""
        return max(1, len(text) // 4)
