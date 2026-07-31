"""Lightweight stand-ins for third-party runtime dependencies.

The development sandbox has no PyPI access, so heavyweight runtime packages
(``sqlalchemy``, ``pydantic``, ``structlog``, ``ccxt`` ...) cannot be installed.
Without them, ``import hermes.*`` fails and the pure-Python research-engine
algorithms cannot be exercised at all.

``install_stubs()`` registers minimal ``sys.modules`` entries for those packages
so that hermes modules import and their deterministic logic can be tested.

Two hard rules:

1. A stub is installed **only** when the real package is genuinely absent, which
   is detected with :func:`importlib.util.find_spec` -- never a bare
   ``try/except ImportError`` (that would also swallow a broken real install).
2. **Only third-party packages are stubbed.** Hermes's own modules are always
   imported for real, so tests assert against production code and never against
   a mock.

Every stubbed run prints a warning header (see ``tests/conftest.py``) so a
partially stubbed run can never be mistaken for a fully verified one. See
``docs/adr/ADR-016-test-execution-strategy.md``.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import logging
import os
import sys
import types
from typing import Any

#: Packages this module knows how to stub, in dependency order.
STUBBABLE_PACKAGES: tuple[str, ...] = (
    "structlog",
    "pydantic",
    "pydantic_settings",
    "sqlalchemy",
    "ccxt",
    "aiosqlite",
)


class _Any:
    """Permissive sentinel standing in for any third-party object.

    It is callable, subscriptable, attribute-permissive and usable in ``X | Y``
    unions, which is what ``hermes.database.models`` needs because it evaluates
    ``Mapped[...]`` annotations at runtime.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    def __call__(self, *args: Any, **kwargs: Any) -> _Any:
        return _Any()

    def __getitem__(self, item: Any) -> _Any:
        return _Any()

    def __getattr__(self, name: str) -> _Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return _Any()

    def __or__(self, other: Any) -> _Any:
        return _Any()

    def __ror__(self, other: Any) -> _Any:
        return _Any()

    def __and__(self, other: Any) -> _Any:
        return _Any()

    def __rand__(self, other: Any) -> _Any:
        return _Any()

    def __invert__(self) -> _Any:
        return _Any()

    # Ordering operators mirror SQLAlchemy column expressions: comparing a
    # column against a value yields another expression, never a bool.
    def __lt__(self, other: Any) -> _Any:
        return _Any()

    def __le__(self, other: Any) -> _Any:
        return _Any()

    def __gt__(self, other: Any) -> _Any:
        return _Any()

    def __ge__(self, other: Any) -> _Any:
        return _Any()

    def __iter__(self) -> Any:
        return iter(())

    def __repr__(self) -> str:
        return "<stub>"


class _StubModule(types.ModuleType):
    """Module whose unknown attributes resolve to :class:`_Any`."""

    def __getattr__(self, name: str) -> _Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return _Any()


def _make_module(name: str, *, is_package: bool = True) -> types.ModuleType:
    """Register a permissive stub module under ``name`` in ``sys.modules``."""
    module = _StubModule(name)
    module.__file__ = f"<stub {name}>"
    spec = importlib.machinery.ModuleSpec(name, None, origin=module.__file__)
    if is_package:
        module.__path__ = []  # type: ignore[attr-defined]
        spec.submodule_search_locations = []
    module.__spec__ = spec
    if "." in name:
        module.__package__ = name.rsplit(".", 1)[0]
        parent = sys.modules.get(module.__package__)
        if parent is not None:
            setattr(parent, name.rsplit(".", 1)[1], module)
    else:
        module.__package__ = name
    sys.modules[name] = module
    return module


# ---------------------------------------------------------------------------
# structlog
# ---------------------------------------------------------------------------


class _StubBoundLogger:
    """Minimal ``structlog`` bound logger: binds context, renders key=value."""

    _LEVELS = ("debug", "info", "warning", "error", "critical", "exception")

    def __init__(self, **context: Any) -> None:
        self._context = context
        self._logger = logging.getLogger("hermes.stub")

    def bind(self, **kwargs: Any) -> _StubBoundLogger:
        return _StubBoundLogger(**{**self._context, **kwargs})

    def unbind(self, *keys: str) -> _StubBoundLogger:
        context = {k: v for k, v in self._context.items() if k not in keys}
        return _StubBoundLogger(**context)

    def new(self, **kwargs: Any) -> _StubBoundLogger:
        return _StubBoundLogger(**kwargs)

    def _emit(self, level: int, event: str, **kwargs: Any) -> None:
        merged = {**self._context, **kwargs}
        rendered = " ".join(f"{key}={value}" for key, value in merged.items())
        self._logger.log(level, f"{event} {rendered}".strip())

    def __getattr__(self, name: str) -> Any:
        if name not in self._LEVELS:
            raise AttributeError(name)
        level = logging.ERROR if name == "exception" else getattr(logging, name.upper())

        def _log(event: str = "", **kwargs: Any) -> None:
            self._emit(level, event, **kwargs)

        return _log


def _install_structlog() -> None:
    structlog = _make_module("structlog")
    _make_module("structlog.stdlib")
    _make_module("structlog.processors")
    _make_module("structlog.dev")
    structlog.get_logger = lambda **context: _StubBoundLogger(**context)  # type: ignore[attr-defined]
    structlog.getLogger = structlog.get_logger  # type: ignore[attr-defined]
    structlog.configure = lambda **kwargs: None  # type: ignore[attr-defined]
    sys.modules["structlog.stdlib"].BoundLogger = _StubBoundLogger  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# pydantic / pydantic-settings
# ---------------------------------------------------------------------------


def _coerce(raw: str, default: Any) -> Any:
    """Coerce an environment string to the type of the field default."""
    if isinstance(default, bool):
        return raw.strip().lower() in ("1", "true", "yes", "on")
    if isinstance(default, int):
        return int(raw)
    if isinstance(default, float):
        return float(raw)
    return raw


class _StubBaseSettings:
    """``pydantic_settings.BaseSettings`` stand-in.

    Populates fields from class-level defaults, then lets ``os.environ``
    override them using ``model_config["env_prefix"]``. ``_env_file`` is
    accepted and ignored so call sites need no conditional logic.
    """

    model_config: dict[str, Any] = {}

    def __init__(self, **overrides: Any) -> None:
        overrides.pop("_env_file", None)
        prefix = str(type(self).model_config.get("env_prefix", ""))

        annotations: dict[str, Any] = {}
        for klass in reversed(type(self).__mro__):
            annotations.update(getattr(klass, "__annotations__", {}))

        for name in annotations:
            if name == "model_config":
                continue
            default = getattr(type(self), name, None)
            if name in overrides:
                setattr(self, name, overrides[name])
                continue
            env_value = os.environ.get(f"{prefix}{name}".upper())
            if env_value is not None:
                setattr(self, name, _coerce(env_value, default))
            else:
                setattr(self, name, default)

    def model_dump(self) -> dict[str, Any]:
        return {k: v for k, v in vars(self).items() if not k.startswith("_")}


def _install_pydantic() -> None:
    pydantic = _make_module("pydantic")
    pydantic.BaseModel = type("BaseModel", (_StubBaseSettings,), {})  # type: ignore[attr-defined]


def _install_pydantic_settings() -> None:
    pydantic_settings = _make_module("pydantic_settings")
    pydantic_settings.BaseSettings = _StubBaseSettings  # type: ignore[attr-defined]
    pydantic_settings.SettingsConfigDict = dict  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# sqlalchemy
# ---------------------------------------------------------------------------


class _StubMetaData:
    """Just enough ``MetaData`` for ``Base.metadata.create_all`` call sites."""

    def __init__(self) -> None:
        self.tables: dict[str, Any] = {}

    def create_all(self, *args: Any, **kwargs: Any) -> None:
        pass

    def drop_all(self, *args: Any, **kwargs: Any) -> None:
        pass


class _StubDeclarativeBase:
    """Subclassable ``DeclarativeBase`` stand-in with kwargs assignment."""

    metadata = _StubMetaData()

    def __init__(self, **kwargs: Any) -> None:
        for key, value in kwargs.items():
            setattr(self, key, value)


class _StubSQLAlchemyError(Exception):
    """``sqlalchemy.exc.SQLAlchemyError`` stand-in."""


class _StubStatementError(_StubSQLAlchemyError):
    """``sqlalchemy.exc.StatementError`` stand-in.

    Mirrors the real ``(statement, params, orig)`` constructor so call sites can
    raise it exactly as they do against real SQLAlchemy.
    """

    def __init__(
        self,
        statement: str | None = None,
        params: Any = None,
        orig: BaseException | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(statement)
        self.statement = statement
        self.params = params
        self.orig = orig


class _StubIntegrityError(_StubStatementError):
    """``sqlalchemy.exc.IntegrityError`` stand-in."""


def _install_sqlalchemy() -> None:
    _make_module("sqlalchemy")
    orm = _make_module("sqlalchemy.orm")
    _make_module("sqlalchemy.ext")
    _make_module("sqlalchemy.ext.asyncio")
    _make_module("sqlalchemy.dialects")
    _make_module("sqlalchemy.dialects.postgresql")
    exc = _make_module("sqlalchemy.exc")
    _make_module("sqlalchemy.engine")

    orm.DeclarativeBase = _StubDeclarativeBase  # type: ignore[attr-defined]
    orm.Mapped = _Any()  # type: ignore[attr-defined]
    exc.SQLAlchemyError = _StubSQLAlchemyError  # type: ignore[attr-defined]
    exc.StatementError = _StubStatementError  # type: ignore[attr-defined]
    exc.IntegrityError = _StubIntegrityError  # type: ignore[attr-defined]
    exc.NoResultFound = type("NoResultFound", (_StubSQLAlchemyError,), {})  # type: ignore[attr-defined]
    exc.OperationalError = type("OperationalError", (_StubStatementError,), {})  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# ccxt / aiosqlite
# ---------------------------------------------------------------------------


def _install_ccxt() -> None:
    ccxt = _make_module("ccxt")
    _make_module("ccxt.async_support")
    ccxt.BaseError = type("BaseError", (Exception,), {})  # type: ignore[attr-defined]
    ccxt.NetworkError = type("NetworkError", (ccxt.BaseError,), {})  # type: ignore[attr-defined]
    ccxt.ExchangeError = type("ExchangeError", (ccxt.BaseError,), {})  # type: ignore[attr-defined]
    sys.modules["ccxt.async_support"].BaseError = ccxt.BaseError  # type: ignore[attr-defined]


def _install_aiosqlite() -> None:
    _make_module("aiosqlite")


_INSTALLERS: dict[str, Any] = {
    "structlog": _install_structlog,
    "pydantic": _install_pydantic,
    "pydantic_settings": _install_pydantic_settings,
    "sqlalchemy": _install_sqlalchemy,
    "ccxt": _install_ccxt,
    "aiosqlite": _install_aiosqlite,
}


def install_stubs() -> list[str]:
    """Install stubs for every absent third-party package.

    Returns:
        Names of the packages that were actually stubbed, in install order.
        An empty list means every real dependency is present and the run is
        fully faithful.
    """
    stubbed: list[str] = []
    for name in STUBBABLE_PACKAGES:
        if name in sys.modules:
            # Already stubbed by an earlier call, or already imported for real.
            if isinstance(sys.modules[name], _StubModule):
                stubbed.append(name)
            continue
        if importlib.util.find_spec(name) is not None:
            continue
        _INSTALLERS[name]()
        stubbed.append(name)
    return stubbed
