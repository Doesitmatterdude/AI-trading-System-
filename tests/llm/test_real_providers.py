"""Offline tests for AnthropicProvider and OpenAIProvider.

Nothing here makes or attempts a network call; the autouse guard in
``tests/llm/conftest.py`` would fail the test if it did. What is proved instead is
structural: the vendor SDK is unreachable from module scope, no constructor accepts
a credential, an unset key is a loud error naming the *setting* and never the key,
cost arithmetic matches the published price table, and a forbidden call context is
refused before the SDK is even looked at.
"""

from __future__ import annotations

import ast
import importlib.util
import inspect
import pathlib
import re

import pytest

from hermes.core.config import Settings
from hermes.llm import anthropic_provider as anthropic_module
from hermes.llm import openai_provider as openai_module
from hermes.llm.anthropic_provider import AnthropicProvider
from hermes.llm.openai_provider import OpenAIProvider
from hermes.llm.provider import REDACTED, LLMRequest
from hermes.llm.router import (
    CallContext,
    DisallowedCallContextError,
    ModelTier,
    TaskType,
)
from tests.llm.conftest import run_async

CREDENTIAL_PARAM_PATTERN = re.compile(r"(key|token|secret|credential)", re.IGNORECASE)

#: (module under test, vendor package name, provider class)
PROVIDER_CASES = [
    (anthropic_module, "anthropic", AnthropicProvider),
    (openai_module, "openai", OpenAIProvider),
]


def make_request(
    *,
    call_context: CallContext = CallContext.USER_REQUEST,
    tier: ModelTier = ModelTier.SMALL,
) -> LLMRequest:
    """Build a minimal request for provider tests."""
    return LLMRequest(
        prompt="p",
        system_prompt="s",
        tier=tier,
        task_type=TaskType.RENDER_EXPLANATION,
        call_context=call_context,
        cache_key="k",
    )


def module_scope_vendor_imports(module: object, vendor: str) -> list[str]:
    """Return vendor imports that appear at module scope in ``module``."""
    source = pathlib.Path(inspect.getsourcefile(module)).read_text()  # type: ignore[arg-type]
    tree = ast.parse(source)
    offenders: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            offenders.extend(a.name for a in node.names if a.name.split(".")[0] == vendor)
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.module.split(".")[0] == vendor:
                offenders.append(node.module)
    return offenders


def function_scope_vendor_imports(module: object, vendor: str) -> list[str]:
    """Return the names of functions inside which ``vendor`` is imported."""
    source = pathlib.Path(inspect.getsourcefile(module)).read_text()  # type: ignore[arg-type]
    tree = ast.parse(source)
    holders: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for inner in ast.walk(node):
            if isinstance(inner, ast.Import) and any(
                a.name.split(".")[0] == vendor for a in inner.names
            ):
                holders.append(node.name)
            elif (
                isinstance(inner, ast.ImportFrom)
                and inner.module
                and inner.module.split(".")[0] == vendor
            ):
                holders.append(node.name)
    return holders


class TestLazySDKImports:
    """The vendor SDK must be importable only from inside a function body."""

    @pytest.mark.parametrize(("module", "vendor", "_cls"), PROVIDER_CASES)
    def test_no_module_scope_vendor_import(
        self, module: object, vendor: str, _cls: type
    ) -> None:
        """No top-level Import/ImportFrom names the vendor package."""
        assert module_scope_vendor_imports(module, vendor) == []

    @pytest.mark.parametrize(("module", "vendor", "_cls"), PROVIDER_CASES)
    def test_vendor_imported_inside_complete(
        self, module: object, vendor: str, _cls: type
    ) -> None:
        """The vendor import lives in _complete, the method that needs it."""
        assert function_scope_vendor_imports(module, vendor) == ["_complete"]

    @pytest.mark.parametrize(("module", "vendor", "_cls"), PROVIDER_CASES)
    def test_vendor_is_not_a_module_attribute(
        self, module: object, vendor: str, _cls: type
    ) -> None:
        """The SDK is not bound at module scope, so nothing else can reach it.

        The module imported successfully at the top of this file, which is itself
        the proof that no SDK needs to be installed for ``hermes.llm`` to import.
        """
        assert not hasattr(module, vendor)

    def test_no_other_hermes_module_names_a_vendor_sdk(self) -> None:
        """Only the two provider modules may mention anthropic/openai in source."""
        src = pathlib.Path(__file__).resolve().parents[2] / "src" / "hermes"
        allowed = {"anthropic_provider.py", "openai_provider.py"}
        pattern = re.compile(r"^\s*(import|from)\s+(anthropic|openai)\b", re.MULTILINE)
        for path in src.rglob("*.py"):
            if path.name in allowed:
                continue
            assert not pattern.search(path.read_text()), path


class TestNoCredentialParameters:
    """Keys come from settings; no constructor may accept one."""

    @pytest.mark.parametrize(("_module", "_vendor", "provider_cls"), PROVIDER_CASES)
    def test_init_has_no_credential_parameter(
        self, _module: object, _vendor: str, provider_cls: type
    ) -> None:
        """__init__ takes settings only."""
        params = inspect.signature(provider_cls.__init__).parameters
        assert set(params) == {"self", "settings"}
        for name in params:
            assert not CREDENTIAL_PARAM_PATTERN.search(name), name

    @pytest.mark.parametrize(("_module", "_vendor", "provider_cls"), PROVIDER_CASES)
    def test_repr_is_redacted(
        self, _module: object, _vendor: str, provider_cls: type
    ) -> None:
        """repr() shows the redaction marker and no key material."""
        provider = provider_cls(settings=Settings(llm_anthropic_api_key="sk-leak-me"))
        assert REDACTED in repr(provider)
        assert "sk-leak-me" not in repr(provider)


class TestMissingKeyIsALoudError:
    """An unset key must raise, naming the setting rather than the value."""

    @pytest.mark.parametrize(
        ("provider_cls", "setting_name"),
        [
            (AnthropicProvider, "HERMES_LLM_ANTHROPIC_API_KEY"),
            (OpenAIProvider, "HERMES_LLM_OPENAI_API_KEY"),
        ],
    )
    def test_empty_key_raises_runtime_error(
        self, provider_cls: type, setting_name: str
    ) -> None:
        """complete() raises RuntimeError mentioning the setting name."""
        provider = provider_cls(
            settings=Settings(llm_anthropic_api_key="", llm_openai_api_key="")
        )
        with pytest.raises(RuntimeError) as excinfo:
            run_async(provider.complete(make_request()))
        message = str(excinfo.value)
        assert setting_name in message
        assert "sk-" not in message

    @pytest.mark.parametrize(
        ("provider_cls", "key_field", "vendor"),
        [
            (AnthropicProvider, "llm_anthropic_api_key", "anthropic"),
            (OpenAIProvider, "llm_openai_api_key", "openai"),
        ],
    )
    def test_error_message_never_echoes_the_key(
        self, provider_cls: type, key_field: str, vendor: str
    ) -> None:
        """With a key set but no SDK installed, the error names the package only."""
        if importlib.util.find_spec(vendor) is not None:
            pytest.skip(f"{vendor} SDK installed: this asserts the missing-SDK path")
        provider = provider_cls(settings=Settings(**{key_field: "sk-super-secret-value"}))
        with pytest.raises(RuntimeError) as excinfo:
            run_async(provider.complete(make_request()))
        message = str(excinfo.value)
        assert "sk-super-secret-value" not in message
        assert "pip install 'hermes[llm]'" in message


class TestCostComputation:
    """Cost must come from the price table, exactly, and never default to free."""

    def test_anthropic_small_tier_cost_is_exact(self) -> None:
        """1000 prompt + 1000 completion tokens on haiku costs 0.0008 + 0.004."""
        cost = AnthropicProvider.estimate_cost_usd("claude-3-5-haiku-20241022", 1000, 1000)
        assert cost == pytest.approx(0.0048)

    def test_openai_small_tier_cost_is_exact(self) -> None:
        """1000 prompt + 1000 completion tokens on gpt-4o-mini costs 0.00075."""
        cost = OpenAIProvider.estimate_cost_usd("gpt-4o-mini", 1000, 1000)
        assert cost == pytest.approx(0.00075)

    def test_cost_scales_linearly_with_tokens(self) -> None:
        """Halving the tokens halves the cost."""
        full = OpenAIProvider.estimate_cost_usd("gpt-4o", 2000, 2000)
        half = OpenAIProvider.estimate_cost_usd("gpt-4o", 1000, 1000)
        assert full == pytest.approx(half * 2)

    def test_zero_tokens_cost_nothing(self) -> None:
        """A zero-token call is free."""
        assert AnthropicProvider.estimate_cost_usd("claude-3-opus-20240229", 0, 0) == 0.0

    @pytest.mark.parametrize(("_module", "_vendor", "provider_cls"), PROVIDER_CASES)
    def test_unpriced_model_raises(
        self, _module: object, _vendor: str, provider_cls: type
    ) -> None:
        """An unknown model must raise rather than be recorded as free."""
        with pytest.raises(KeyError, match="No price entry"):
            provider_cls.estimate_cost_usd("not-a-real-model", 100, 100)

    @pytest.mark.parametrize(("module", "_vendor", "_cls"), PROVIDER_CASES)
    def test_every_default_model_is_priced(
        self, module: object, _vendor: str, _cls: type
    ) -> None:
        """Every tier's default model has a price entry."""
        defaults = module.DEFAULT_MODELS  # type: ignore[attr-defined]
        prices = module.PRICE_PER_1K  # type: ignore[attr-defined]
        assert set(defaults) == set(ModelTier)
        for model in defaults.values():
            assert model in prices

    @pytest.mark.parametrize(("module", "_vendor", "_cls"), PROVIDER_CASES)
    def test_price_rises_with_tier(self, module: object, _vendor: str, _cls: type) -> None:
        """SMALL is cheaper than MEDIUM which is cheaper than LARGE."""
        defaults = module.DEFAULT_MODELS  # type: ignore[attr-defined]
        prices = module.PRICE_PER_1K  # type: ignore[attr-defined]
        small = prices[defaults[ModelTier.SMALL]]
        medium = prices[defaults[ModelTier.MEDIUM]]
        large = prices[defaults[ModelTier.LARGE]]
        assert small[0] < medium[0] < large[0]
        assert small[1] < medium[1] < large[1]


class TestModelResolution:
    """Model names come from settings first, then the provider default table."""

    def test_settings_override_wins(self) -> None:
        """A configured model name overrides the provider default."""
        provider = AnthropicProvider(settings=Settings(llm_model_small="claude-custom"))
        assert provider.model_for(ModelTier.SMALL) == "claude-custom"

    def test_default_table_used_when_unset(self) -> None:
        """An empty override falls through to DEFAULT_MODELS."""
        provider = OpenAIProvider(settings=Settings(llm_model_medium=""))
        assert provider.model_for(ModelTier.MEDIUM) == "gpt-4o"


class TestContextGuardPrecedesSDK:
    """A forbidden context is refused before the SDK is reached."""

    @pytest.mark.parametrize(("_module", "_vendor", "provider_cls"), PROVIDER_CASES)
    @pytest.mark.parametrize(
        "context",
        [
            CallContext.LOOP,
            CallContext.POLLING_JOB,
            CallContext.SCHEDULED_TASK,
            CallContext.BACKGROUND_TASK,
        ],
    )
    def test_forbidden_context_refused_before_import(
        self, _module: object, _vendor: str, provider_cls: type, context: CallContext
    ) -> None:
        """DisallowedCallContextError beats the missing-SDK RuntimeError.

        With a key configured and no SDK installed, reaching the import would raise
        RuntimeError. Getting DisallowedCallContextError instead proves the guard
        runs first and the SDK is never touched.
        """
        provider = provider_cls(
            settings=Settings(
                llm_anthropic_api_key="sk-configured", llm_openai_api_key="sk-configured"
            )
        )
        with pytest.raises(DisallowedCallContextError):
            run_async(provider.complete(make_request(call_context=context)))
