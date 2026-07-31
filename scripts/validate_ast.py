#!/usr/bin/env python3
"""Parse every Python file in the repository and fail loudly on any error.

A cheap, dependency-free gate that catches syntax errors and unparseable files
before the slower lint, type and test steps run. Unlike ``import``, it touches no
third-party package, so it gives the same answer in CI and in an offline sandbox.

Usage:

    python3 scripts/validate_ast.py [path ...]

Defaults to ``src``, ``tests`` and ``scripts``. Exit codes: 0 all files parse,
1 at least one file does not, 2 nothing was found to check.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TARGETS = ("src", "tests", "scripts")
SKIP_DIRS = {"__pycache__", ".git", ".venv", "venv", "build", "dist"}


def python_files(targets: list[str]) -> list[Path]:
    """Collect every .py file under the given targets, skipping caches."""
    found: list[Path] = []
    for target in targets:
        base = (REPO_ROOT / target) if not Path(target).is_absolute() else Path(target)
        if base.is_file() and base.suffix == ".py":
            found.append(base)
            continue
        for path in sorted(base.rglob("*.py")):
            if SKIP_DIRS & set(path.parts):
                continue
            found.append(path)
    return found


def main(argv: list[str]) -> int:
    """Parse each file and report every failure."""
    targets = argv[1:] or list(DEFAULT_TARGETS)
    files = python_files(targets)

    if not files:
        print(f"FAILED: no Python files found under {targets}", file=sys.stderr)
        return 2

    failures: list[str] = []
    for path in files:
        relative = path.relative_to(REPO_ROOT) if path.is_relative_to(REPO_ROOT) else path
        try:
            ast.parse(path.read_text(), filename=str(path))
        except SyntaxError as exc:
            failures.append(f"{relative}:{exc.lineno}:{exc.offset}: {exc.msg}")
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            failures.append(f"{relative}: {type(exc).__name__}: {exc}")

    if failures:
        print(f"FAILED: {len(failures)} of {len(files)} file(s) did not parse:", file=sys.stderr)
        for failure in failures:
            print(f"  - {failure}", file=sys.stderr)
        return 1

    print(f"OK: all {len(files)} Python files parse")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
