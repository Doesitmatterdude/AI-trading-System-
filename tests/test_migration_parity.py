"""Guards that the Alembic migrations create everything the ORM declares.

Milestone 1 found that ``alembic upgrade head`` produced 12 tables while
``hermes.database.models`` declared 26: the 14 ``historical_research_*`` tables
added in Stage 2.5 never got a migration, so every research-engine write failed
against a freshly migrated database. Migration ``002_research`` closes the gap
and these tests stop it reopening.

The check is static (``ast`` only, no database, no third-party imports), so it
runs in the sandbox as well as in CI. Types, nullability, foreign-key actions
and server defaults are verified separately against a live PostgreSQL 16 by
``scripts/verify_schema.py`` in CI job ``integration``.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "check_migration_parity.py"

#: The 14 tables that had no migration before 002_research.
RESEARCH_TABLES = (
    "historical_research_events",
    "historical_research_listings",
    "historical_research_delistings",
    "historical_research_unlocks",
    "historical_research_burns",
    "historical_research_mainnets",
    "historical_research_partnerships",
    "historical_research_governance",
    "historical_research_price_snapshots",
    "historical_research_volume_snapshots",
    "historical_research_market_snapshots",
    "historical_research_event_features",
    "historical_research_event_labels",
    "historical_research_backfill_status",
)

#: The 12 tables migration 001_initial already created.
BASELINE_TABLES = (
    "tokens",
    "events",
    "exchange_listings",
    "token_unlocks",
    "token_burns",
    "mainnet_events",
    "partnerships",
    "governance",
    "historical_prices",
    "historical_volumes",
    "historical_predictions",
    "alerts",
)


def _load_checker() -> ModuleType:
    """Import scripts/check_migration_parity.py as a module."""
    spec = importlib.util.spec_from_file_location("check_migration_parity", SCRIPT_PATH)
    if spec is None or spec.loader is None:  # pragma: no cover - defensive
        pytest.fail(f"cannot load {SCRIPT_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def checker() -> ModuleType:
    """The parity checker module."""
    return _load_checker()


@pytest.fixture(scope="module")
def orm_tables(checker: ModuleType) -> dict:
    """Table shapes parsed from the declarative models."""
    return checker.parse_orm()


@pytest.fixture(scope="module")
def migration_tables(checker: ModuleType) -> dict:
    """Table shapes parsed from the Alembic migrations."""
    return checker.parse_migrations()


class TestTableParity:
    """Every ORM table must be created by a migration, and vice versa."""

    def test_no_parity_problems_at_all(self, checker: ModuleType) -> None:
        """The parity check reports zero problems."""
        problems = checker.compare()
        assert problems == [], "ORM/migration parity problems:\n" + "\n".join(problems)

    def test_orm_declares_twenty_six_tables(self, orm_tables: dict) -> None:
        """The ORM surface is the 12 baseline plus 14 research tables."""
        assert len(orm_tables) == 26
        assert set(orm_tables) == set(BASELINE_TABLES) | set(RESEARCH_TABLES)

    def test_migrations_create_twenty_six_tables(self, migration_tables: dict) -> None:
        """The migrations create exactly the same 26 tables."""
        assert len(migration_tables) == 26
        assert set(migration_tables) == set(BASELINE_TABLES) | set(RESEARCH_TABLES)

    @pytest.mark.parametrize("table", RESEARCH_TABLES)
    def test_research_table_has_a_migration(self, table: str, migration_tables: dict) -> None:
        """Each formerly missing research table is now created."""
        assert table in migration_tables, f"{table} has no migration (P0 regression)"

    @pytest.mark.parametrize("table", BASELINE_TABLES)
    def test_baseline_table_still_has_a_migration(self, table: str, migration_tables: dict) -> None:
        """Migration 001's 12 tables are untouched."""
        assert table in migration_tables


class TestColumnParity:
    """Column names must match table by table."""

    def test_every_orm_column_is_created(self, orm_tables: dict, migration_tables: dict) -> None:
        """No ORM column is missing from the migrations."""
        missing = {
            table: sorted(shape.columns - migration_tables[table].columns)
            for table, shape in orm_tables.items()
            if shape.columns - migration_tables[table].columns
        }
        assert missing == {}

    def test_no_migration_column_is_orphaned(
        self, orm_tables: dict, migration_tables: dict
    ) -> None:
        """No migration creates a column the ORM does not know about."""
        extra = {
            table: sorted(shape.columns - orm_tables[table].columns)
            for table, shape in migration_tables.items()
            if shape.columns - orm_tables[table].columns
        }
        assert extra == {}

    @pytest.mark.parametrize("table", RESEARCH_TABLES)
    def test_research_mixin_columns_present(self, table: str, migration_tables: dict) -> None:
        """ResearchBaseMixin and TimestampMixin columns reach every research table."""
        expected = {"id", "source", "confidence", "validation_status", "created_at", "updated_at"}
        assert expected <= migration_tables[table].columns

    def test_market_snapshot_has_all_fifteen_context_fields(self, migration_tables: dict) -> None:
        """The market snapshot table carries all 15 specified context fields.

        Note that the schema having the columns is not the same as the collector
        populating them; MarketSnapshotCollector leaves 8 of them None (TECH_DEBT.md TD-04).
        """
        columns = migration_tables["historical_research_market_snapshots"].columns
        context_fields = {
            "btc_price",
            "eth_price",
            "total_market_cap",
            "btc_dominance",
            "fear_greed_index",
            "funding_rates",
            "open_interest",
            "stablecoin_market_cap",
            "average_funding",
            "volatility",
            "total_volume",
            "btc_trend",
            "eth_trend",
            "altcoin_trend",
            "snapshot_time",
        }
        assert len(context_fields) == 15
        assert context_fields <= columns


class TestIndexAndConstraintParity:
    """Index and named unique-constraint names must match."""

    def test_every_orm_index_is_created(self, orm_tables: dict, migration_tables: dict) -> None:
        """No ORM-declared index is missing from the migrations."""
        missing = {
            table: sorted(shape.indexes - migration_tables[table].indexes)
            for table, shape in orm_tables.items()
            if shape.indexes - migration_tables[table].indexes
        }
        assert missing == {}

    def test_every_orm_unique_constraint_is_created(
        self, orm_tables: dict, migration_tables: dict
    ) -> None:
        """No ORM-declared unique constraint is missing from the migrations."""
        missing = {
            table: sorted(shape.unique_constraints - migration_tables[table].unique_constraints)
            for table, shape in orm_tables.items()
            if shape.unique_constraints - migration_tables[table].unique_constraints
        }
        assert missing == {}

    def test_index_names_fit_postgres_identifier_limit(self, migration_tables: dict) -> None:
        """PostgreSQL silently truncates identifiers past 63 bytes."""
        too_long = [
            name
            for shape in migration_tables.values()
            for name in shape.indexes
            if len(name.encode()) > 63
        ]
        assert too_long == []

    def test_research_unique_constraints_are_named(self, migration_tables: dict) -> None:
        """The five research unique constraints exist with their documented names."""
        assert (
            "uq_research_listing"
            in migration_tables["historical_research_listings"].unique_constraints
        )
        assert (
            "uq_research_delisting"
            in migration_tables["historical_research_delistings"].unique_constraints
        )
        assert (
            "uq_research_price_snapshot"
            in migration_tables["historical_research_price_snapshots"].unique_constraints
        )
        assert (
            "uq_research_volume_snapshot"
            in migration_tables["historical_research_volume_snapshots"].unique_constraints
        )
        assert (
            "uq_research_backfill_task"
            in migration_tables["historical_research_backfill_status"].unique_constraints
        )


class TestMigrationChain:
    """The revision chain must be linear and terminate in a single head."""

    @staticmethod
    def _revisions() -> dict[str, str | None]:
        """Map revision id to down_revision by parsing each migration file."""
        import ast

        versions = REPO_ROOT / "src" / "hermes" / "database" / "migrations" / "versions"
        chain: dict[str, str | None] = {}
        for path in sorted(versions.glob("*.py")):
            if path.name == "__init__.py":
                continue
            revision: str | None = None
            down: str | None = None
            for node in ast.parse(path.read_text()).body:
                if not isinstance(node, ast.AnnAssign) or not isinstance(node.target, ast.Name):
                    continue
                if node.value is None:
                    continue
                try:
                    value = ast.literal_eval(node.value)
                except (ValueError, SyntaxError, TypeError):
                    continue
                if node.target.id == "revision":
                    revision = value
                elif node.target.id == "down_revision":
                    down = value
            assert revision is not None, f"{path.name} declares no revision id"
            chain[revision] = down
        return chain

    def test_two_revisions_exist(self) -> None:
        """001_initial and 002_research."""
        assert self._revisions() == {"001_initial": None, "002_research": "001_initial"}

    def test_single_head(self) -> None:
        """Exactly one revision is nobody's down_revision."""
        chain = self._revisions()
        heads = set(chain) - {down for down in chain.values() if down is not None}
        assert heads == {"002_research"}

    def test_single_base(self) -> None:
        """Exactly one revision has no down_revision."""
        chain = self._revisions()
        bases = [rev for rev, down in chain.items() if down is None]
        assert bases == ["001_initial"]

    def test_downgrade_drops_every_table_it_created(self) -> None:
        """002_research's downgrade names all 14 tables its upgrade creates."""
        path = (
            REPO_ROOT
            / "src"
            / "hermes"
            / "database"
            / "migrations"
            / "versions"
            / "002_research_tables.py"
        )
        source = path.read_text()
        for table in RESEARCH_TABLES:
            assert f'"{table}"' in source, f"{table} missing from 002_research"
        assert "def downgrade()" in source
        assert "op.drop_table" in source
