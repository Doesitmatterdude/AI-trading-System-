"""Tests for the provider contract, the cache-key function and MockProvider.

The structural-impossibility test lives here: even when the router is bypassed
entirely, ``LLMProvider.complete()`` refuses a forbidden call context. That is the
guarantee that an LLM call cannot be made from a loop, a polling job or a
scheduled task.
"""

from __future__ import annotations

import inspect
import re

import pytest

from hermes.llm.provider import (
    REDACTED,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    MockProvider,
    compute_cache_key,
)
from hermes.llm.router import (
    CallContext,
    DisallowedCallContextError,
    ModelTier,
    TaskType,
)
from tests.llm.conftest import run_async

#: Digest of a fixed input, pinned so a change to the derivation is caught here.
EXPECTED_DIGEST = "9ce8de464d3468cb4a664c76172cef0778ca71a8655c393ba3fa83e8612ee7a1"

#: Names that would indicate a credential. ``max_tokens`` / ``prompt_tokens`` /
#: ``cache_key`` are deliberately *not* matched: they are counts and a digest.
CREDENTIAL_PATTERN = re.compile(
    r"(api_?key|secret|credential|password|passwd|access_token|bearer|auth)", re.IGNORECASE
)


def make_request(
    *,
    cache_key: str = "key-a",
    call_context: CallContext = CallContext.USER_REQUEST,
    task_type: TaskType = TaskType.RENDER_EXPLANATION,
    tier: ModelTier = ModelTier.SMALL,
) -> LLMRequest:
    """Build a minimal LLMRequest for provider tests."""
    return LLMRequest(
        prompt="Render this explanation.",
        system_prompt="You are a transcriber.",
        tier=tier,
        task_type=task_type,
        call_context=call_context,
        template_id="render_explanation",
        template_version="1.0.0",
        cache_key=cache_key,
    )


class TestAbstractContract:
    """LLMProvider is an ABC with a final complete() and abstract _complete()."""

    def test_cannot_instantiate_abc(self) -> None:
        """LLMProvider itself must not be instantiable."""
        with pytest.raises(TypeError):
            LLMProvider()  # type: ignore[abstract]

    def test_complete_and_name_are_abstract(self) -> None:
        """_complete and name are the only abstract members."""
        assert LLMProvider.__abstractmethods__ == frozenset({"_complete", "name"})

    def test_complete_is_concrete(self) -> None:
        """complete() is concrete so the context guard cannot be omitted."""
        assert "complete" not in LLMProvider.__abstractmethods__
        assert not getattr(LLMProvider.complete, "__isabstractmethod__", False)

    def test_mock_provider_does_not_override_complete(self) -> None:
        """MockProvider inherits the guarded template method verbatim."""
        assert "complete" not in MockProvider.__dict__

    def test_subclass_missing_complete_cannot_instantiate(self) -> None:
        """A provider that forgets _complete fails at construction."""

        class Incomplete(LLMProvider):
            @property
            def name(self) -> str:
                return "incomplete"

        with pytest.raises(TypeError):
            Incomplete()  # type: ignore[abstract]


class TestMockProviderDeterminism:
    """MockProvider must be byte-for-byte reproducible and always free."""

    def test_same_request_twice_is_identical(self) -> None:
        """Two calls with the same request produce identical response fields."""
        provider = MockProvider()
        request = make_request()
        first = run_async(provider.complete(request))
        second = run_async(provider.complete(request))
        assert first.to_dict() == second.to_dict()

    def test_different_cache_key_yields_different_text(self) -> None:
        """Requests differing only in cache_key produce different text."""
        provider = MockProvider()
        first = run_async(provider.complete(make_request(cache_key="key-a")))
        second = run_async(provider.complete(make_request(cache_key="key-b")))
        assert first.text != second.text

    def test_cost_is_always_zero(self) -> None:
        """MockProvider can never move the credit budget."""
        provider = MockProvider()
        for task_type in TaskType:
            response = run_async(provider.complete(make_request(task_type=task_type)))
            assert response.cost_usd == 0.0

    def test_provider_name_is_mock(self) -> None:
        """Responses carry the provider name for attribution."""
        provider = MockProvider()
        response = run_async(provider.complete(make_request()))
        assert response.provider == "mock"
        assert provider.name == "mock"

    def test_latency_is_deterministic(self) -> None:
        """latency_ms is fixed so no assertion can flake on timing."""
        response = run_async(MockProvider().complete(make_request()))
        assert response.latency_ms == 0

    def test_token_counts_derive_from_length(self) -> None:
        """Token counts are a pure function of text length."""
        response = run_async(MockProvider().complete(make_request()))
        assert response.prompt_tokens > 0
        assert response.completion_tokens > 0
        assert response.total_tokens == response.prompt_tokens + response.completion_tokens

    def test_canned_responses_are_used(self) -> None:
        """A canned response keyed by cache_key overrides the synthesized text."""
        provider = MockProvider(canned={"key-a": "canned text"})
        assert run_async(provider.complete(make_request(cache_key="key-a"))).text == "canned text"
        assert (
            run_async(provider.complete(make_request(cache_key="key-z"))).text != "canned text"
        )

    def test_model_used_records_the_tier(self) -> None:
        """model_used names the tier so spend can be attributed."""
        response = run_async(MockProvider().complete(make_request(tier=ModelTier.MEDIUM)))
        assert response.model_used == "mock-medium"


class TestCallContextGuardAtProviderLayer:
    """The guard must bite even when the router is bypassed."""

    @pytest.mark.parametrize(
        "context",
        [
            CallContext.LOOP,
            CallContext.POLLING_JOB,
            CallContext.SCHEDULED_TASK,
            CallContext.BACKGROUND_TASK,
        ],
    )
    def test_forbidden_context_refused_without_router(self, context: CallContext) -> None:
        """complete() raises for a forbidden context; the router was never used."""
        provider = MockProvider()
        with pytest.raises(DisallowedCallContextError):
            run_async(provider.complete(make_request(call_context=context)))
        assert provider.call_count == 0

    @pytest.mark.parametrize(
        "context",
        [CallContext.USER_REQUEST, CallContext.EVENT_TRIGGERED, CallContext.MANUAL_REPORT],
    )
    def test_allowed_context_passes_through(self, context: CallContext) -> None:
        """An allowed context reaches _complete."""
        provider = MockProvider()
        run_async(provider.complete(make_request(call_context=context)))
        assert provider.call_count == 1


class TestComputeCacheKey:
    """The cache key is a stable, process-independent digest of four inputs."""

    def test_exact_digest_for_fixed_input(self) -> None:
        """The digest is pinned, so a silent change to the derivation fails here."""
        key = compute_cache_key(
            template_id="t",
            template_version="1.0.0",
            tier=ModelTier.SMALL,
            slots={"a": "b"},
        )
        assert key == EXPECTED_DIGEST

    def test_stable_across_calls(self) -> None:
        """Repeated calls with equal input produce equal keys."""
        kwargs = {
            "template_id": "render",
            "template_version": "1.0.0",
            "tier": ModelTier.SMALL,
            "slots": {"conclusion": "up", "confidence": "0.8"},
        }
        assert compute_cache_key(**kwargs) == compute_cache_key(**kwargs)  # type: ignore[arg-type]

    def test_slot_insertion_order_does_not_matter(self) -> None:
        """Semantically identical slot dicts yield the same key."""
        first = compute_cache_key(
            template_id="render",
            template_version="1.0.0",
            tier=ModelTier.SMALL,
            slots={"a": "1", "b": "2"},
        )
        second = compute_cache_key(
            template_id="render",
            template_version="1.0.0",
            tier=ModelTier.SMALL,
            slots={"b": "2", "a": "1"},
        )
        assert first == second

    def test_version_change_changes_key(self) -> None:
        """Bumping the template version invalidates the cached response."""
        base = dict(template_id="render", tier=ModelTier.SMALL, slots={"a": "1"})
        assert compute_cache_key(template_version="1.0.0", **base) != compute_cache_key(  # type: ignore[arg-type]
            template_version="1.1.0", **base  # type: ignore[arg-type]
        )

    def test_slot_value_change_changes_key(self) -> None:
        """A different slot value is a different request."""
        base = dict(template_id="render", template_version="1.0.0", tier=ModelTier.SMALL)
        assert compute_cache_key(slots={"a": "1"}, **base) != compute_cache_key(  # type: ignore[arg-type]
            slots={"a": "2"}, **base  # type: ignore[arg-type]
        )

    def test_tier_change_changes_key(self) -> None:
        """The tier is part of the key: a different model is a different answer."""
        base = dict(template_id="render", template_version="1.0.0", slots={"a": "1"})
        assert compute_cache_key(tier=ModelTier.SMALL, **base) != compute_cache_key(  # type: ignore[arg-type]
            tier=ModelTier.MEDIUM, **base  # type: ignore[arg-type]
        )


class TestNoCredentialSurface:
    """Requests, responses and reprs must be credential-free by construction."""

    def test_request_field_set_is_pinned(self) -> None:
        """The field set is pinned so a credential field cannot be added quietly."""
        assert set(LLMRequest.__dataclass_fields__) == {
            "prompt",
            "system_prompt",
            "tier",
            "task_type",
            "call_context",
            "max_tokens",
            "temperature",
            "template_id",
            "template_version",
            "cache_key",
        }

    def test_request_has_no_credential_field(self) -> None:
        """No LLMRequest field name matches a credential pattern."""
        for name in LLMRequest.__dataclass_fields__:
            assert not CREDENTIAL_PATTERN.search(name), name

    def test_request_to_dict_has_no_credential_field(self) -> None:
        """to_dict() cannot expose what the dataclass does not hold."""
        data = make_request().to_dict()
        assert "cache_key" in data
        for name in data:
            assert not CREDENTIAL_PATTERN.search(name), name

    def test_response_to_dict_has_no_key_field(self) -> None:
        """LLMResponse token counts are numbers, not credentials."""
        data = LLMResponse(text="t", model_used="m").to_dict()
        assert set(data) == {
            "text",
            "model_used",
            "prompt_tokens",
            "completion_tokens",
            "cost_usd",
            "cached",
            "latency_ms",
            "provider",
        }

    def test_repr_is_redacted(self) -> None:
        """repr() and str() both show the redaction marker."""
        provider = MockProvider()
        assert REDACTED in repr(provider)
        assert REDACTED in str(provider)

    def test_provider_init_takes_no_credential(self) -> None:
        """MockProvider's constructor accepts no credential parameter."""
        for name in inspect.signature(MockProvider.__init__).parameters:
            assert not CREDENTIAL_PATTERN.search(name), name
