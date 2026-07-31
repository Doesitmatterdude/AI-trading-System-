"""Conftest for plugin tests.

Intentionally empty of import machinery.

Third-party dependencies are stubbed once, centrally, by ``tests/stubs.py`` via
the root ``tests/conftest.py``. Hermes's own modules (``hermes.core.logging``,
``hermes.core.plugin``, ``hermes.plugins.research_engine.*``) are always imported
for real: mocking them made tests assert against ``MagicMock`` instead of
production code, and the ``sys.modules`` mutation leaked into unrelated test
files. Add only genuinely plugin-scoped fixtures here.
"""

from __future__ import annotations
