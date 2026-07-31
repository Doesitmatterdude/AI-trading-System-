"""Prove no API key reaches a repr, a request, a prompt or a log line.

Distinctive sentinels are injected through the environment, then every surface this
stage adds is searched for them: provider reprs, ``LLMRequest.to_dict()`` and
``LLMResponse.to_dict()``, the rendered prompts of every built-in template, and the
recorded output of every log site in ``hermes.llm``.

Log assertions use the ``RecordingLogger`` from ``tests/llm/conftest.py`` rather than
``caplog`` for the *positive* checks, because an unconfigured real ``structlog`` in CI
writes to stdout instead of stdlib logging. ``caplog`` is still asserted here as a
belt-and-braces negative check, which is valid in both environments.
"""

from __future__ import annotations

import logging

import pytest

from hermes.core.config import Settings, get_settings
from hermes.llm import anthropic_provider as anthropic_module
from hermes.llm import budget as budget_module
from hermes.llm import cache as cache_module
from hermes.llm import prompts as prompts_module
from hermes.llm import provider as provider_module
from hermes.llm import router as router_module
from hermes.llm.anthropic_provider import AnthropicProvider
from hermes.llm.budget import BudgetExhaustedError, BudgetTracker
from hermes.llm.cache import InMemoryLLMCache
from hermes.llm.openai_provider import OpenAIProvider
from hermes.llm.prompts import BUILTIN_TEMPLATES, build_request, explanation_to_slots
from hermes.llm.provider import REDACTED, LLMResponse, MockProvider
from hermes.llm.router import CallContext, ModelRouter, ModelTier, TaskType
from hermes.plugins.research_engine.explainability import Explanation
from tests.llm.conftest import run_async

ANTHROPIC_SENTINEL = "sk-ant-SENTINEL-anthropic-must-never-appear"
OPENAI_SENTINEL = "sk-proj-SENTINEL-openai-must-never-appear"
SENTINELS = (ANTHROPIC_SENTINEL, OPENAI_SENTINEL)

#: Every module in hermes.llm that owns a module-level ``logger``.
LOGGING_MODULES = (
    router_module,
    provider_module,
    prompts_module,
    cache_module,
    budget_module,
    anthropic_module,
)


@pytest.fixture
def keyed_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Settings carrying both sentinel keys, loaded from the environment."""
    monkeypatch.setenv("HERMES_LLM_ANTHROPIC_API_KEY", ANTHROPIC_SENTINEL)
    monkeypatch.setenv("HERMES_LLM_OPENAI_API_KEY", OPENAI_SENTINEL)
    get_settings.cache_clear()
    settings = get_settings()
    assert settings.llm_anthropic_api_key == ANTHROPIC_SENTINEL
    assert settings.llm_openai_api_key == OPENAI_SENTINEL
    return settings


def assert_no_sentinel(text: str, *, where: str) -> None:
    """Fail if any sentinel appears in ``text``."""
    for sentinel in SENTINELS:
        assert sentinel not in text, f"{sentinel} leaked into {where}"


class TestSentinelsAreActuallyLoaded:
    """Guard against a vacuous suite: the keys must really be set."""

    def test_settings_carry_the_sentinels(self, keyed_settings: Settings) -> None:
        """If this fails, every other test here proves nothing."""
        assert keyed_settings.llm_anthropic_api_key == ANTHROPIC_SENTINEL
        assert keyed_settings.llm_openai_api_key == OPENAI_SENTINEL

    def test_providers_can_read_them(self, keyed_settings: Settings) -> None:
        """The providers do see the configured key, so redaction is meaningful."""
        assert AnthropicProvider(settings=keyed_settings)._api_key() == ANTHROPIC_SENTINEL
        assert OpenAIProvider(settings=keyed_settings)._api_key() == OPENAI_SENTINEL


class TestProviderRepr:
    """repr() and str() must redact."""

    def test_anthropic_repr_redacts(self, keyed_settings: Settings) -> None:
        """The Anthropic provider shows the marker, not the key."""
        provider = AnthropicProvider(settings=keyed_settings)
        assert_no_sentinel(repr(provider), where="AnthropicProvider repr")
        assert_no_sentinel(str(provider), where="AnthropicProvider str")
        assert REDACTED in repr(provider)

    def test_openai_repr_redacts(self, keyed_settings: Settings) -> None:
        """The OpenAI provider shows the marker, not the key."""
        provider = OpenAIProvider(settings=keyed_settings)
        assert_no_sentinel(repr(provider), where="OpenAIProvider repr")
        assert_no_sentinel(str(provider), where="OpenAIProvider str")
        assert REDACTED in repr(provider)

    def test_provider_dict_is_not_exposed(self, keyed_settings: Settings) -> None:
        """Even a naive f-string of the provider is safe."""
        provider = AnthropicProvider(settings=keyed_settings)
        assert_no_sentinel(f"{provider}", where="f-string of provider")
        assert_no_sentinel(f"{provider!r}", where="f-string repr of provider")


class TestRequestAndResponseSerialization:
    """Serialized requests and responses are credential-free by construction."""

    def test_request_to_dict(self, keyed_settings: Settings) -> None:
        """A request built from every template carries no key."""
        slots = explanation_to_slots(Explanation(conclusion="c", confidence=0.5))
        for template in BUILTIN_TEMPLATES:
            request = build_request(
                template, slots, call_context=CallContext.USER_REQUEST, tier=ModelTier.SMALL
            )
            assert_no_sentinel(str(request.to_dict()), where=f"{template.template_id} request")
            assert_no_sentinel(repr(request), where=f"{template.template_id} request repr")

    def test_response_to_dict(self, keyed_settings: Settings) -> None:
        """A MockProvider response carries no key."""
        slots = explanation_to_slots(Explanation(conclusion="c", confidence=0.5))
        request = build_request(
            BUILTIN_TEMPLATES[0],
            slots,
            call_context=CallContext.USER_REQUEST,
            tier=ModelTier.SMALL,
        )
        response = run_async(MockProvider().complete(request))
        assert_no_sentinel(str(response.to_dict()), where="response to_dict")
        assert_no_sentinel(repr(response), where="response repr")


class TestRenderedPrompts:
    """No key may be embedded in a template or reach a prompt."""

    def test_no_builtin_template_contains_a_sentinel(self, keyed_settings: Settings) -> None:
        """Templates are static text; assert they hold no credential."""
        for template in BUILTIN_TEMPLATES:
            assert_no_sentinel(template.system_prompt, where=f"{template.template_id} system")
            assert_no_sentinel(template.user_template, where=f"{template.template_id} user")

    def test_rendered_prompts_are_clean(self, keyed_settings: Settings) -> None:
        """Every built-in renders without picking up a key from settings."""
        slots = explanation_to_slots(Explanation(conclusion="c", confidence=0.5))
        for template in BUILTIN_TEMPLATES:
            system, user = template.render(slots)
            assert_no_sentinel(system, where=f"{template.template_id} rendered system")
            assert_no_sentinel(user, where=f"{template.template_id} rendered user")


class TestLogSites:
    """Every log site this stage adds must be sentinel-free."""

    def test_full_cycle_logs_are_clean(
        self, keyed_settings: Settings, recording_logger, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A MockProvider cycle, budget warnings and a router escalation all log clean.

        This exercises the log sites in router, provider, prompts, cache and budget
        in one pass, then searches the recorded output.
        """
        recorders = [recording_logger(module) for module in LOGGING_MODULES]
        caplog.set_level(logging.DEBUG)

        # Router: normal route plus an escalation (WARNING log site).
        router = ModelRouter(settings=keyed_settings)
        router.route(TaskType.RENDER_EXPLANATION, call_context=CallContext.USER_REQUEST)
        router.route(
            TaskType.RENDER_EXPLANATION,
            call_context=CallContext.USER_REQUEST,
            input_chars=1_000_000,
        )

        # Prompts: registration plus render.
        slots = explanation_to_slots(Explanation(conclusion="c", confidence=0.5))
        request = build_request(
            BUILTIN_TEMPLATES[0],
            slots,
            call_context=CallContext.USER_REQUEST,
            tier=ModelTier.SMALL,
        )

        # Provider: a complete DEBUG log site.
        response = run_async(MockProvider().complete(request))

        # Cache: miss, set, hit, eviction and purge log sites.
        cache = InMemoryLLMCache(ttl_seconds=3600, max_entries=1)
        cache.get(request.cache_key)
        cache.set(request.cache_key, response)
        cache.get(request.cache_key)
        cache.set("another-key", response)

        # Budget: cross every warning threshold plus the exhaustion log site.
        tracker = BudgetTracker(
            10.0, warning_thresholds="0.5,0.8,0.95", reserve_fraction=0.0
        )
        priced = LLMResponse(
            text="t", model_used="m", cost_usd=9.9, provider="anthropic", prompt_tokens=1
        )
        tracker.record_spend(
            priced, task_type=TaskType.SUMMARIZE, tier=ModelTier.SMALL
        )
        with pytest.raises(BudgetExhaustedError):
            tracker.check_affordable(
                5.0, task_type=TaskType.REPORT_GENERATION, tier=ModelTier.MEDIUM
            )

        recorded = "\n".join(recorder.rendered() for recorder in recorders)
        assert recorded, "expected at least one log record to have been captured"
        assert_no_sentinel(recorded, where="hermes.llm log records")
        assert_no_sentinel(caplog.text, where="caplog output")

    def test_missing_key_error_is_clean(self, recording_logger) -> None:
        """The unset-key RuntimeError names the setting, never the value."""
        recorder = recording_logger(anthropic_module)
        provider = AnthropicProvider(
            settings=Settings(llm_anthropic_api_key="", llm_openai_api_key="")
        )
        with pytest.raises(RuntimeError) as excinfo:
            run_async(provider.complete(_minimal_request()))
        assert "HERMES_LLM_ANTHROPIC_API_KEY" in str(excinfo.value)
        assert_no_sentinel(str(excinfo.value), where="missing-key error")
        assert_no_sentinel(recorder.rendered(), where="anthropic log records")

    def test_configured_key_never_reaches_an_exception(
        self, keyed_settings: Settings
    ) -> None:
        """With a key set and no SDK installed, the error still holds no key."""
        import importlib.util

        if importlib.util.find_spec("anthropic") is not None:
            pytest.skip("anthropic SDK installed: this asserts the missing-SDK path")
        provider = AnthropicProvider(settings=keyed_settings)
        with pytest.raises(RuntimeError) as excinfo:
            run_async(provider.complete(_minimal_request()))
        assert_no_sentinel(str(excinfo.value), where="missing-SDK error")


class TestSettingsDump:
    """A settings dump is the most likely accidental leak; document the risk."""

    def test_model_dump_does_contain_the_key(self, keyed_settings: Settings) -> None:
        """Settings.model_dump() DOES hold the key, so it must never be logged.

        Asserting this explicitly keeps the risk visible: the protection is that no
        module in hermes.llm passes settings or a settings dump to a logger, which
        the next test verifies by source inspection.
        """
        assert keyed_settings.model_dump()["llm_anthropic_api_key"] == ANTHROPIC_SENTINEL

    def test_no_llm_module_logs_settings(self) -> None:
        """No log call in hermes.llm passes settings, a dump, or a key field."""
        import pathlib
        import re

        llm_dir = pathlib.Path(__file__).resolve().parents[2] / "src" / "hermes" / "llm"
        forbidden = re.compile(
            r"(settings=|model_dump\(\)|api_key=self|_api_key\(\)|llm_anthropic_api_key=|"
            r"llm_openai_api_key=)"
        )
        inspected = 0
        for path in llm_dir.glob("*.py"):
            for match in re.finditer(r"log(?:ger)?\.\w+\((.*?)\)", path.read_text(), re.DOTALL):
                inspected += 1
                assert not forbidden.search(match.group(1)), f"{path}: {match.group(0)[:120]}"
        assert inspected >= 10, f"expected to inspect many log calls, found {inspected}"


def _minimal_request():  # noqa: ANN202
    """Build the smallest valid request for provider error-path tests."""
    from hermes.llm.provider import LLMRequest

    return LLMRequest(
        prompt="p",
        system_prompt="s",
        tier=ModelTier.SMALL,
        task_type=TaskType.RENDER_EXPLANATION,
        call_context=CallContext.USER_REQUEST,
        cache_key="k",
    )
