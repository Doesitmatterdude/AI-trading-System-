"""Tests for the ``HERMES_LLM_*`` settings block added in Stage 4A.

The defaults matter as much as the plumbing: a freshly deployed cost-control
layer must spend nothing until it is explicitly switched on, and no credential
may ever have a non-empty default.
"""

from __future__ import annotations

import pytest

from hermes.core.config import Settings, get_settings


class TestLLMSettingDefaults:
    """Every new setting must have the documented safe default."""

    def test_llm_disabled_by_default(self) -> None:
        """The LLM layer is off until explicitly enabled."""
        assert get_settings().llm_enabled is False

    def test_provider_defaults_to_mock(self) -> None:
        """The default provider spends nothing."""
        assert get_settings().llm_provider == "mock"

    def test_model_names_default_to_empty(self) -> None:
        """Empty model names mean 'use the provider default for that tier'."""
        settings = get_settings()
        assert settings.llm_model_small == ""
        assert settings.llm_model_medium == ""
        assert settings.llm_model_large == ""

    def test_budget_defaults(self) -> None:
        """Budget, conversion rate, thresholds and reserve carry planned defaults."""
        settings = get_settings()
        assert settings.llm_total_credit_budget == 1900.0
        assert settings.llm_credits_per_usd == 1.0
        assert settings.llm_budget_warning_thresholds == "0.5,0.8,0.95"
        assert settings.llm_budget_reserve_fraction == 0.2

    def test_cache_defaults(self) -> None:
        """Cache TTL and capacity carry planned defaults."""
        settings = get_settings()
        assert settings.llm_cache_ttl_seconds == 86400
        assert settings.llm_cache_max_entries == 1000

    def test_escalation_threshold_default(self) -> None:
        """The escalation trigger is a concrete, testable character count."""
        assert get_settings().llm_escalation_input_char_threshold == 8000


class TestCredentialDefaults:
    """No credential may be hardcoded or defaulted to anything usable."""

    def test_api_keys_default_to_empty_string(self) -> None:
        """Both provider keys default to the empty string."""
        settings = get_settings()
        assert settings.llm_anthropic_api_key == ""
        assert settings.llm_openai_api_key == ""

    def test_no_llm_setting_default_looks_like_a_credential(self) -> None:
        """Scan the class defaults: no key-ish field has a non-empty default."""
        for name in ("llm_anthropic_api_key", "llm_openai_api_key"):
            assert getattr(Settings, name) == ""


class TestEnvironmentOverrides:
    """The HERMES_ prefix must actually reach the new fields."""

    def test_total_credit_budget_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """HERMES_LLM_TOTAL_CREDIT_BUDGET overrides the default as a float."""
        monkeypatch.setenv("HERMES_LLM_TOTAL_CREDIT_BUDGET", "250.5")
        get_settings.cache_clear()
        assert get_settings().llm_total_credit_budget == 250.5

    def test_anthropic_key_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """HERMES_LLM_ANTHROPIC_API_KEY overrides the empty default."""
        monkeypatch.setenv("HERMES_LLM_ANTHROPIC_API_KEY", "sk-ant-test-override")
        get_settings.cache_clear()
        assert get_settings().llm_anthropic_api_key == "sk-ant-test-override"

    def test_enabled_override_is_coerced_to_bool(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """HERMES_LLM_ENABLED is coerced from its string form to a bool."""
        monkeypatch.setenv("HERMES_LLM_ENABLED", "true")
        get_settings.cache_clear()
        assert get_settings().llm_enabled is True


class TestEnvExampleParity:
    """.env.example must document every new setting."""

    def test_every_llm_setting_appears_in_env_example(self) -> None:
        """Each llm_* field has a matching HERMES_LLM_* line in .env.example."""
        import pathlib

        env_example = (
            pathlib.Path(__file__).resolve().parents[2] / ".env.example"
        ).read_text()
        llm_fields = [
            name for name in Settings.__annotations__ if name.startswith("llm_")
        ]
        assert llm_fields, "expected llm_* fields on Settings"
        for name in llm_fields:
            assert f"HERMES_{name.upper()}=" in env_example

    def test_env_example_contains_no_real_key(self) -> None:
        """Credential lines in .env.example are placeholders only."""
        import pathlib

        env_example = (
            pathlib.Path(__file__).resolve().parents[2] / ".env.example"
        ).read_text()
        assert "HERMES_LLM_ANTHROPIC_API_KEY=your-key-here" in env_example
        assert "HERMES_LLM_OPENAI_API_KEY=your-key-here" in env_example
        assert "sk-ant-" not in env_example
        assert "sk-proj-" not in env_example
