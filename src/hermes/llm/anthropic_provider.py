"""Anthropic backend for the Hermes LLM layer.

This is the **only** module in Hermes allowed to name the ``anthropic`` SDK, and it
names it inside :meth:`AnthropicProvider._complete` rather than at module scope --
the same lazy-import pattern :meth:`hermes.core.bus.RedisStreamsBus.start` uses for
``redis``. Consequences:

* ``import hermes.llm.anthropic_provider`` succeeds with no SDK installed, so the
  package stays importable offline and in CI without the optional ``llm`` extra.
* An AST test can prove the SDK is unreachable from module scope.

The API key is read from :class:`hermes.core.config.Settings` only. The constructor
accepts **no** key parameter, so there is no call site at which a credential could
be hardcoded.

See ``docs/adr/ADR-017-llm-provider-abstraction.md``.
"""

from __future__ import annotations

import time
from typing import Any

from hermes.core.config import Settings, get_settings
from hermes.core.logging import get_logger
from hermes.llm.provider import LLMProvider, LLMRequest, LLMResponse
from hermes.llm.router import ModelTier, resolve_model_name

logger = get_logger(module="llm_anthropic")

#: Name of the setting holding the credential, used in error messages.
API_KEY_SETTING = "HERMES_LLM_ANTHROPIC_API_KEY"

#: Default model per tier. Overridable per tier via ``HERMES_LLM_MODEL_*``.
DEFAULT_MODELS: dict[ModelTier, str] = {
    ModelTier.SMALL: "claude-3-5-haiku-20241022",
    ModelTier.MEDIUM: "claude-3-5-sonnet-20241022",
    ModelTier.LARGE: "claude-3-opus-20240229",
}

#: (prompt, completion) USD price per 1000 tokens.
#:
#: Best-effort published rates; they will drift. They are isolated to this module
#: and asserted only against themselves, so a price correction is a one-line change
#: with no test churn (recorded in ADR-018).
PRICE_PER_1K: dict[str, tuple[float, float]] = {
    "claude-3-5-haiku-20241022": (0.0008, 0.004),
    "claude-3-5-sonnet-20241022": (0.003, 0.015),
    "claude-3-opus-20240229": (0.015, 0.075),
}


class AnthropicProvider(LLMProvider):
    """LLM provider backed by the Anthropic Messages API.

    Args:
        settings: Settings to read the API key and model overrides from. Defaults
            to :func:`hermes.core.config.get_settings`. There is deliberately no
            key parameter.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings if settings is not None else get_settings()

    @property
    def name(self) -> str:
        """Always ``"anthropic"``."""
        return "anthropic"

    def model_for(self, tier: ModelTier) -> str:
        """Resolve the model name for a tier.

        Args:
            tier: The tier to resolve.

        Returns:
            The settings override if set, otherwise the entry in
            :data:`DEFAULT_MODELS`.

        Raises:
            ValueError: If the tier has neither an override nor a default.
        """
        return resolve_model_name(tier, self._settings, DEFAULT_MODELS)

    @staticmethod
    def estimate_cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> float:
        """Compute the USD cost of a call from :data:`PRICE_PER_1K`.

        Args:
            model: The model that served the request.
            prompt_tokens: Tokens consumed by the prompt.
            completion_tokens: Tokens produced in the completion.

        Returns:
            The cost in USD.

        Raises:
            KeyError: If the model has no price entry, so an unpriced call can
                never be silently recorded as free.
        """
        if model not in PRICE_PER_1K:
            raise KeyError(
                f"No price entry for model '{model}'. Add it to "
                "hermes.llm.anthropic_provider.PRICE_PER_1K rather than recording "
                "the call as free."
            )
        prompt_price, completion_price = PRICE_PER_1K[model]
        return (prompt_tokens / 1000.0) * prompt_price + (
            completion_tokens / 1000.0
        ) * completion_price

    def _api_key(self) -> str:
        """Return the configured API key.

        Returns:
            The key from settings.

        Raises:
            RuntimeError: If the key is empty. The message names the setting and
                never echoes key material.
        """
        key = str(self._settings.llm_anthropic_api_key or "")
        if not key:
            raise RuntimeError(
                f"{API_KEY_SETTING} is not configured. Set it in the environment "
                "or .env; AnthropicProvider never accepts a key as an argument."
            )
        return key

    async def _complete(self, request: LLMRequest) -> LLMResponse:
        """Send the request to the Anthropic Messages API.

        Args:
            request: The fully rendered request, already context-checked by
                :meth:`hermes.llm.provider.LLMProvider.complete`.

        Returns:
            The completion, with cost computed from :data:`PRICE_PER_1K`.

        Raises:
            RuntimeError: If the API key is unset or the ``anthropic`` package is
                not installed.
        """
        api_key = self._api_key()

        try:
            import anthropic
        except ImportError as exc:
            raise RuntimeError(
                "anthropic package is required for AnthropicProvider. "
                "Install it with: pip install 'hermes[llm]'"
            ) from exc

        model = self.model_for(request.tier)
        started = time.monotonic()
        client: Any = anthropic.AsyncAnthropic(api_key=api_key)
        message = await client.messages.create(
            model=model,
            max_tokens=request.max_tokens,
            temperature=request.temperature,
            system=request.system_prompt,
            messages=[{"role": "user", "content": request.prompt}],
        )
        latency_ms = int((time.monotonic() - started) * 1000)

        text = "".join(
            getattr(block, "text", "") for block in getattr(message, "content", []) or []
        )
        prompt_tokens = int(getattr(message.usage, "input_tokens", 0))
        completion_tokens = int(getattr(message.usage, "output_tokens", 0))
        cost_usd = self.estimate_cost_usd(model, prompt_tokens, completion_tokens)

        logger.info(
            "llm_completion",
            provider=self.name,
            model_used=model,
            task_type=str(request.task_type),
            tier=str(request.tier),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
        )
        return LLMResponse(
            text=text,
            model_used=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=cost_usd,
            cached=False,
            latency_ms=latency_ms,
            provider=self.name,
        )
