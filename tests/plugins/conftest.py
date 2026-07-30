"""Conftest for plugins tests.

Mocks unavailable dependencies so research engine modules can be imported
without requiring the full dependency stack (sqlalchemy, structlog, etc.).

This conftest is loaded by pytest before test module collection, allowing
us to mock missing dependencies in sys.modules.
"""

from __future__ import annotations

import importlib
import sys
import types
from unittest.mock import MagicMock


def _make_mock_module(name: str) -> types.ModuleType:
    """Create a real ModuleType that acts as a mock module.

    Uses a real ModuleType instance so the import system recognizes it
    properly (has __spec__, __loader__, etc.).
    """
    mod = types.ModuleType(name)
    mod.__package__ = name.rsplit(".", 1)[0] if "." in name else name
    mod.__path__ = []
    mod.__file__ = f"<mock {name}>"
    mod.__all__ = []
    mod.__loader__ = None  # type: ignore[assignment]
    mod.__spec__ = importlib.machinery.ModuleSpec(name, None, origin=f"<mock {name}>")
    mod.__spec__.submodule_search_locations = []
    return mod


def _mock_attr_module(name: str) -> types.ModuleType:
    """Create a mock module that returns MagicMock for any attribute access."""
    mod = _make_mock_module(name)

    class _AttrModule(types.ModuleType):
        def __getattr__(self, attr: str) -> MagicMock:
            return MagicMock()

    new_mod = _AttrModule(name)
    new_mod.__package__ = mod.__package__
    new_mod.__path__ = mod.__path__  # type: ignore[assignment]
    new_mod.__file__ = mod.__file__
    new_mod.__all__ = mod.__all__  # type: ignore[assignment]
    new_mod.__loader__ = mod.__loader__
    new_mod.__spec__ = mod.__spec__
    return new_mod


# Mock sqlalchemy before anything else can import it
if "sqlalchemy" not in sys.modules:
    _sa = _mock_attr_module("sqlalchemy")
    _sa_ext = _mock_attr_module("sqlalchemy.ext")
    _sa_ext_asyncio = _mock_attr_module("sqlalchemy.ext.asyncio")
    _sa_ext_asyncio.AsyncSession = type("AsyncSession", (), {})  # type: ignore[attr-defined]
    _sa_ext_asyncio.async_sessionmaker = type("async_sessionmaker", (), {})  # type: ignore[attr-defined]
    _sa_orm = _mock_attr_module("sqlalchemy.orm")
    sys.modules["sqlalchemy"] = _sa
    sys.modules["sqlalchemy.ext"] = _sa_ext
    sys.modules["sqlalchemy.ext.asyncio"] = _sa_ext_asyncio
    sys.modules["sqlalchemy.orm"] = _sa_orm

# Mock structlog
if "structlog" not in sys.modules:
    _structlog = _mock_attr_module("structlog")
    _structlog.get_logger = MagicMock(return_value=MagicMock())  # type: ignore[attr-defined]
    _structlog_stdlib = _mock_attr_module("structlog.stdlib")
    sys.modules["structlog"] = _structlog
    sys.modules["structlog.stdlib"] = _structlog_stdlib

# Mock hermes.core.logging - this provides get_logger used by all engines
# We mock it here because structlog (the real dep) is not installed
if "hermes.core.logging" not in sys.modules:
    _hermes_core_logging = _mock_attr_module("hermes.core.logging")
    _hermes_core_logging.get_logger = MagicMock(return_value=MagicMock())  # type: ignore[attr-defined]
    sys.modules["hermes.core.logging"] = _hermes_core_logging

# Mock hermes.core.plugin
if "hermes.core.plugin" not in sys.modules:
    _core_plugin = _mock_attr_module("hermes.core.plugin")
    _core_plugin.HermesPlugin = type("HermesPlugin", (), {})  # type: ignore[attr-defined]
    sys.modules["hermes.core.plugin"] = _core_plugin

# Mock other research engine submodules that __init__.py imports
# These have their own heavy dependencies (aiohttp, redis, etc.)
_re_submodules = [
    "hermes.plugins.research_engine.backfill",
    "hermes.plugins.research_engine.features",
    "hermes.plugins.research_engine.market_snapshot",
    "hermes.plugins.research_engine.persistence",
    "hermes.plugins.research_engine.quality",
    "hermes.plugins.research_engine.search",
    "hermes.plugins.research_engine.validation",
]
for _mod_name in _re_submodules:
    if _mod_name not in sys.modules:
        sys.modules[_mod_name] = _mock_attr_module(_mod_name)
