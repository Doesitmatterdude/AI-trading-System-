#!/usr/bin/env python3
"""Static parity check between the ORM models and the Alembic migrations.

Answers one question without needing a database, a network or any third-party
package: **does ``alembic upgrade head`` create everything the ORM declares?**

It parses ``src/hermes/database/models.py`` and every file under
``src/hermes/database/migrations/versions/`` with :mod:`ast` and compares:

* table names
* column names per table
* index names per table (both ``index=True`` columns and ``__table_args__``)
* named ``UniqueConstraint`` names per table

This is deliberately a *name-level* check. Types, nullability, foreign-key
actions and server defaults can only be confirmed against a live server, which
is what ``scripts/verify_schema.py`` does in CI job ``integration``.

Exit code 0 means parity, 1 means a mismatch, 2 means the check itself could not
run. Run it from the repository root:

    python3 scripts/check_migration_parity.py
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
MODELS_PATH = REPO_ROOT / "src" / "hermes" / "database" / "models.py"
VERSIONS_DIR = REPO_ROOT / "src" / "hermes" / "database" / "migrations" / "versions"


class TableShape:
    """Name-level shape of one table."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.columns: set[str] = set()
        self.indexes: set[str] = set()
        self.unique_constraints: set[str] = set()

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"TableShape({self.name!r}, {len(self.columns)} cols)"


def _literal(node: ast.expr) -> object | None:
    """Return a literal value, or None when the node is not a literal."""
    try:
        return ast.literal_eval(node)
    except (ValueError, SyntaxError, TypeError):
        return None


def _kwarg(call: ast.Call, name: str) -> ast.expr | None:
    """Return the value node of keyword ``name`` on ``call``."""
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    return None


def _call_name(node: ast.expr) -> str | None:
    """Return the dotted callee name of a Call node, e.g. ``op.create_table``."""
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        parts = [func.attr]
        current: ast.expr = func.value
        while isinstance(current, ast.Attribute):
            parts.append(current.attr)
            current = current.value
        if isinstance(current, ast.Name):
            parts.append(current.id)
        return ".".join(reversed(parts))
    return None


# ---------------------------------------------------------------------------
# ORM side
# ---------------------------------------------------------------------------


def _mixin_bases(class_def: ast.ClassDef) -> list[str]:
    """Return the simple names of a class's bases."""
    return [base.id for base in class_def.bases if isinstance(base, ast.Name)]


def _own_columns_and_indexes(
    class_def: ast.ClassDef, table_name: str
) -> tuple[set[str], set[str], set[str]]:
    """Extract columns, index names and unique-constraint names declared here."""
    columns: set[str] = set()
    indexes: set[str] = set()
    uniques: set[str] = set()

    for node in class_def.body:
        # column declarations: name: Mapped[...] = mapped_column(...)
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            call_name = _call_name(node.value) if node.value is not None else None
            if call_name != "mapped_column":
                continue
            column = node.target.id
            columns.add(column)
            call = node.value
            assert isinstance(call, ast.Call)
            if _literal(_kwarg(call, "index") or ast.Constant(False)) is True:
                indexes.add(f"ix_{table_name}_{column}")
            if _literal(_kwarg(call, "unique") or ast.Constant(False)) is True:
                # SQLAlchemy emits an auto-named UNIQUE constraint; record the
                # column so the migration side can match on the same token.
                uniques.add(f"<unnamed unique on {column}>")

        # __table_args__ = (Index(...), UniqueConstraint(..., name=...))
        if isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if "__table_args__" not in targets:
                continue
            elements = node.value.elts if isinstance(node.value, ast.Tuple) else [node.value]
            for element in elements:
                name = _call_name(element)
                if not isinstance(element, ast.Call) or not element.args:
                    continue
                if name == "Index":
                    index_name = _literal(element.args[0])
                    if isinstance(index_name, str):
                        indexes.add(index_name)
                elif name == "UniqueConstraint":
                    constraint_name = _literal(_kwarg(element, "name") or ast.Constant(None))
                    if isinstance(constraint_name, str):
                        uniques.add(constraint_name)
    return columns, indexes, uniques


def parse_orm(path: Path = MODELS_PATH) -> dict[str, TableShape]:
    """Parse the declarative models into name-level table shapes."""
    tree = ast.parse(path.read_text())
    classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}

    def inherited(class_def: ast.ClassDef, table_name: str) -> tuple[set[str], set[str], set[str]]:
        columns: set[str] = set()
        indexes: set[str] = set()
        uniques: set[str] = set()
        for base_name in _mixin_bases(class_def):
            base = classes.get(base_name)
            if base is None:
                continue
            sub_cols, sub_idx, sub_uq = inherited(base, table_name)
            own_cols, own_idx, own_uq = _own_columns_and_indexes(base, table_name)
            columns |= sub_cols | own_cols
            indexes |= sub_idx | own_idx
            uniques |= sub_uq | own_uq
        return columns, indexes, uniques

    shapes: dict[str, TableShape] = {}
    for class_def in classes.values():
        table_name: str | None = None
        for node in class_def.body:
            if (
                isinstance(node, ast.Assign)
                and any(t.id == "__tablename__" for t in node.targets if isinstance(t, ast.Name))
                and isinstance(_literal(node.value), str)
            ):
                table_name = str(_literal(node.value))
        if table_name is None:
            continue

        shape = TableShape(table_name)
        for source in (
            inherited(class_def, table_name),
            _own_columns_and_indexes(class_def, table_name),
        ):
            cols, idx, uq = source
            shape.columns |= cols
            shape.indexes |= idx
            shape.unique_constraints |= uq
        shapes[table_name] = shape
    return shapes


# ---------------------------------------------------------------------------
# Migration side
# ---------------------------------------------------------------------------


def _column_helpers(tree: ast.Module) -> dict[str, list[str]]:
    """Map module-level helper functions to the column names they return.

    Migration 002 factors the columns shared by all 14 research tables into
    ``_uuid_pk()`` and ``_research_common()``. This resolves such helpers so the
    parser sees the same columns the migration actually creates.
    """
    helpers: dict[str, list[str]] = {}
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        columns: list[str] = []
        for sub in ast.walk(node):
            if _call_name(sub) == "sa.Column" and isinstance(sub, ast.Call) and sub.args:
                name = _literal(sub.args[0])
                if isinstance(name, str):
                    columns.append(name)
        if columns:
            helpers[node.name] = columns
    return helpers


def parse_migrations(versions_dir: Path = VERSIONS_DIR) -> dict[str, TableShape]:
    """Parse every migration's upgrade() into name-level table shapes."""
    shapes: dict[str, TableShape] = {}
    files = sorted(p for p in versions_dir.glob("*.py") if p.name != "__init__.py")
    if not files:
        raise RuntimeError(f"no migration files found in {versions_dir}")

    for path in files:
        tree = ast.parse(path.read_text())
        helpers = _column_helpers(tree)

        for node in ast.walk(tree):
            name = _call_name(node)
            if not isinstance(node, ast.Call) or not node.args:
                continue

            if name == "op.create_table":
                table_name = _literal(node.args[0])
                if not isinstance(table_name, str):
                    continue
                shape = shapes.setdefault(table_name, TableShape(table_name))
                for arg in node.args[1:]:
                    # *_research_common() / _uuid_pk() style helper expansion
                    target = arg.value if isinstance(arg, ast.Starred) else arg
                    helper = _call_name(target)
                    if helper in helpers:
                        shape.columns.update(helpers[helper])
                        continue
                    if not isinstance(target, ast.Call) or not target.args:
                        continue
                    if helper == "sa.Column":
                        column = _literal(target.args[0])
                        if isinstance(column, str):
                            shape.columns.add(column)
                    elif helper == "sa.UniqueConstraint":
                        constraint_name = _literal(_kwarg(target, "name") or ast.Constant(None))
                        if isinstance(constraint_name, str):
                            shape.unique_constraints.add(constraint_name)
                        else:
                            for column_arg in target.args:
                                column = _literal(column_arg)
                                if isinstance(column, str):
                                    shape.unique_constraints.add(f"<unnamed unique on {column}>")

            elif name == "op.create_index":
                index_name = _literal(node.args[0])
                table_name = _literal(node.args[1]) if len(node.args) > 1 else None
                if isinstance(index_name, str) and isinstance(table_name, str):
                    shapes.setdefault(table_name, TableShape(table_name)).indexes.add(index_name)

    return shapes


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------


def compare() -> list[str]:
    """Return a list of human-readable parity problems (empty means parity)."""
    orm = parse_orm()
    migrations = parse_migrations()
    problems: list[str] = []

    missing_tables = sorted(set(orm) - set(migrations))
    extra_tables = sorted(set(migrations) - set(orm))
    for table in missing_tables:
        problems.append(f"table {table}: declared by the ORM but never created by a migration")
    for table in extra_tables:
        problems.append(f"table {table}: created by a migration but not declared by the ORM")

    for table in sorted(set(orm) & set(migrations)):
        want, have = orm[table], migrations[table]
        for label, wanted, present in (
            ("column", want.columns, have.columns),
            ("index", want.indexes, have.indexes),
            ("unique constraint", want.unique_constraints, have.unique_constraints),
        ):
            for item in sorted(wanted - present):
                problems.append(f"{table}: {label} {item!r} in the ORM but not in any migration")
            for item in sorted(present - wanted):
                problems.append(f"{table}: {label} {item!r} in a migration but not in the ORM")
    return problems


def main() -> int:
    """Run the parity check and report."""
    try:
        orm = parse_orm()
        migrations = parse_migrations()
        problems = compare()
    except Exception as exc:  # noqa: BLE001 - the script must fail loudly
        print(f"FAILED: migration parity check could not run: {exc}", file=sys.stderr)
        return 2

    print(f"ORM tables:       {len(orm)}")
    print(f"Migration tables: {len(migrations)}")

    if problems:
        print(f"\nFAILED: {len(problems)} ORM/migration parity problem(s):", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1

    print(
        f"OK: migrations create every table, column, index and named unique "
        f"constraint the ORM declares ({len(orm)} tables)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
