"""Structure verification tests that run without external dependencies.

These tests validate the project structure and basic Python constructs
without requiring sqlalchemy, pydantic, or other runtime dependencies.
"""

import importlib
import pathlib


class TestProjectStructure:
    """Verify the project directory structure is correct."""

    def test_src_hermes_package_exists(self):
        """src/hermes/ should be a valid Python package."""
        src_path = pathlib.Path(__file__).parent.parent / "src" / "hermes"
        assert src_path.exists()
        assert (src_path / "__init__.py").exists()

    def test_core_package_exists(self):
        """src/hermes/core/ should be a valid Python package."""
        core_path = pathlib.Path(__file__).parent.parent / "src" / "hermes" / "core"
        assert core_path.exists()
        assert (core_path / "__init__.py").exists()
        assert (core_path / "config.py").exists()
        assert (core_path / "plugin.py").exists()

    def test_database_package_exists(self):
        """src/hermes/database/ should be a valid Python package."""
        db_path = pathlib.Path(__file__).parent.parent / "src" / "hermes" / "database"
        assert db_path.exists()
        assert (db_path / "__init__.py").exists()
        assert (db_path / "models.py").exists()
        assert (db_path / "session.py").exists()

    def test_plugins_package_exists(self):
        """src/hermes/plugins/ should be a valid Python package."""
        plugins_path = pathlib.Path(__file__).parent.parent / "src" / "hermes" / "plugins"
        assert plugins_path.exists()
        assert (plugins_path / "__init__.py").exists()

    def test_llm_package_exists(self):
        """src/hermes/llm/ should contain the full Stage 4A cost-control layer."""
        llm_path = pathlib.Path(__file__).parent.parent / "src" / "hermes" / "llm"
        assert llm_path.exists()
        for module in ("__init__", "provider", "router", "prompts", "cache", "budget"):
            assert (llm_path / f"{module}.py").exists()

    def test_llm_vendor_providers_are_separate_modules(self):
        """Vendor SDKs live in their own modules and nowhere else."""
        llm_path = pathlib.Path(__file__).parent.parent / "src" / "hermes" / "llm"
        assert (llm_path / "anthropic_provider.py").exists()
        assert (llm_path / "openai_provider.py").exists()
        assert (llm_path / "fallback.py").exists()

    def test_docker_files_exist(self):
        """Docker configuration files should exist."""
        root = pathlib.Path(__file__).parent.parent
        assert (root / "docker-compose.yml").exists()
        assert (root / "docker" / "Dockerfile").exists()

    def test_env_example_exists(self):
        """Environment example file should exist."""
        root = pathlib.Path(__file__).parent.parent
        assert (root / ".env.example").exists()

    def test_pyproject_toml_exists(self):
        """pyproject.toml should exist."""
        root = pathlib.Path(__file__).parent.parent
        assert (root / "pyproject.toml").exists()


class TestHermesPackageImport:
    """Test that the hermes package can be imported."""

    def test_import_hermes(self):
        """hermes package should be importable."""
        import hermes

        assert hermes.__version__ == "0.1.0"

    def test_import_hermes_core(self):
        """hermes.core package should be importable."""
        spec = importlib.util.find_spec("hermes.core")
        assert spec is not None

    def test_import_hermes_database(self):
        """hermes.database package should be importable."""
        spec = importlib.util.find_spec("hermes.database")
        assert spec is not None

    def test_import_hermes_plugins(self):
        """hermes.plugins package should be importable."""
        spec = importlib.util.find_spec("hermes.plugins")
        assert spec is not None
