"""Fixtures for ``tests/llm``: no network, no leaked settings cache, capturable logs.

Two guarantees this directory enforces structurally rather than by convention:

1. **No test in this directory may touch the network.** ``_forbid_network`` is
   ``autouse`` and patches every stdlib entry point a client library would use to
   open a socket, so a real provider accidentally wired into a test fails loudly
   instead of spending credits. Only ``MockProvider`` can therefore be exercised.
2. **No test in this directory may leak settings.** ``_clear_settings_cache``
   clears the ``get_settings`` ``lru_cache`` before and after every test, so an
   ``HERMES_LLM_*`` environment override cannot bleed into another test.

``RecordingLogger`` exists because assertions about log output must hold under both
the offline ``structlog`` stub and the real ``structlog`` in CI. The stub routes
through stdlib ``logging`` (so ``caplog`` sees it) while an unconfigured real
``structlog`` writes straight to stdout (so ``caplog`` does not). Patching a
module's ``logger`` global asserts the production call site itself -- the event
name and its keyword arguments -- which is both stronger and environment
independent. ``caplog`` is still used for *negative* assertions, which are valid
either way.
"""

from __future__ import annotations

import asyncio
import socket
from collections.abc import Iterator
from typing import Any

import pytest

from hermes.core.config import get_settings

NETWORK_FORBIDDEN_MESSAGE = "network access is forbidden in LLM tests"


def run_async(coro: Any) -> Any:
    """Run a coroutine synchronously, matching the suite-wide test convention.

    Args:
        coro: The coroutine to run.

    Returns:
        Whatever the coroutine returns.
    """
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _forbid_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make outbound socket connections raise for the duration of every test."""

    def _blocked(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError(NETWORK_FORBIDDEN_MESSAGE)

    monkeypatch.setattr(socket.socket, "connect", _blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)


@pytest.fixture(autouse=True)
def _clear_settings_cache() -> Iterator[None]:
    """Clear the cached ``Settings`` singleton around every test."""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class RecordingLogger:
    """Structlog-shaped logger that records calls instead of emitting them.

    Attributes:
        records: ``(level, event, kwargs)`` tuples in call order.
    """

    def __init__(self) -> None:
        self.records: list[tuple[str, str, dict[str, Any]]] = []

    def _record(self, level: str) -> Any:
        def _log(event: str = "", **kwargs: Any) -> None:
            self.records.append((level, event, kwargs))

        return _log

    def __getattr__(self, name: str) -> Any:
        if name in ("debug", "info", "warning", "error", "critical", "exception"):
            return self._record(name)
        raise AttributeError(name)

    def bind(self, **kwargs: Any) -> RecordingLogger:
        """Return self; context binding is irrelevant to the assertions."""
        return self

    def events(self, level: str | None = None) -> list[str]:
        """Return recorded event names, optionally filtered by level."""
        return [event for lvl, event, _ in self.records if level is None or lvl == level]

    def rendered(self) -> str:
        """Return every record flattened to one string, for substring assertions."""
        parts: list[str] = []
        for level, event, kwargs in self.records:
            rendered_kwargs = " ".join(f"{key}={value}" for key, value in kwargs.items())
            parts.append(f"{level} {event} {rendered_kwargs}")
        return "\n".join(parts)


@pytest.fixture
def recording_logger(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Return a factory that swaps a module's ``logger`` for a ``RecordingLogger``."""

    def _install(module: Any) -> RecordingLogger:
        recorder = RecordingLogger()
        monkeypatch.setattr(module, "logger", recorder)
        return recorder

    return _install
